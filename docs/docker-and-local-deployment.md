# Docker and local deployment

One command starts the whole application: PostgreSQL, the FastAPI backend, the dashboard and n8n.

```text
 Browser ──► Dashboard (nginx, :3000) ─ static files only
    │
    └──────► FastAPI backend (:8000) ──► PostgreSQL (internal only)
                  ▲   LLM · RAG · guardrails · tools
                  │
 External events ► n8n (:5678) ── Slack
              (calls http://backend:8000 inside the Compose network)
```

| Service | Image | Host address | Data |
|---|---|---|---|
| `database` | `postgres:16-alpine` | not published (internal only) | volume `postgres_data` |
| `backend` | built from `Dockerfile` (`python:3.12-slim`, non-root) | http://localhost:8000 (docs at `/docs`) | none |
| `frontend` | built from `frontend/Dockerfile` (Node build, then `nginx-unprivileged`) | http://localhost:3000 | none |
| `n8n` | `docker.n8n.io/n8nio/n8n:1.78.1` | http://localhost:5678 | volume `n8n_data` |

Every published port is bound to `127.0.0.1`, so nothing is reachable from other machines.
There is no Redis, worker or pgvector: embeddings are stored as `float8[]` and compared in Python.

**Prerequisites.** Docker Engine with Compose v2 (`docker compose version`).

## First start

```bash
cp .env.example .env
```

Edit `.env` and set, in its Docker section:

- `POSTGRES_PASSWORD`: letters and digits only (it is placed inside a connection URL).
- `N8N_ENCRYPTION_KEY`: generate once with `python -c "import secrets; print(secrets.token_hex(32))"`, keep it out of Git and back it up.
- `INTEGRATION_API_KEY`: a random secret (same command). Without it `/integrations/*` answers 503.
- `LLM_MODEL` / `LLM_API_KEY` and `EMBEDDING_MODEL` / `EMBEDDING_API_KEY` for real classification and retrieval. Without them the stack still starts: classification fails safely (tickets go to `awaiting_human`) and retrieval returns an error instead of invented results.

```bash
docker compose config --quiet     # validates the file and fails if a required value is missing
docker compose up --build
```

Compose starts the database, waits until it accepts connections, starts the backend, waits for its
`/health` route (which runs `SELECT 1`), then starts the dashboard and n8n.

## Everyday commands

```bash
docker compose up -d --build      # start in the background (rebuilds changed images)
docker compose ps                 # state and health of each service
docker compose logs -f backend    # follow one service (omit the name for all)
docker compose restart backend    # restart one service; the others keep running
docker compose stop               # stop everything, keep all data
docker compose start              # start it again
bash scripts/verify_docker.sh     # health, n8n -> backend connectivity, create a ticket
bash scripts/verify_docker.sh --restart   # ...and prove the ticket survives stop/start
```

## Database schema, the first user and seed data

`docker compose up` runs a one-shot **`migrate`** service (`alembic upgrade head`) that must finish before the backend starts, so the schema is created and changed in exactly one controlled place and never by the
application. A database created by an earlier version is adopted safely (back it up first): [Database and migrations](database-and-migrations.md). If the migration fails, the backend never starts: read `docker compose logs migrate`.

Every endpoint except `/health` needs a signed-in user, and there is **no default account**. Create the first administrator once (the password is asked for without echo; it is never printed):

```bash
docker compose run --rm backend python -m scripts.manage_users create --username YOU --role admin
```

Then sign in at http://localhost:3000. For non-interactive use pass the password in an environment variable instead: `docker compose run --rm -e NEW_PASSWORD backend python -m scripts.manage_users create --username YOU --role admin --password-env NEW_PASSWORD`.

Seeding is explicit, never automatic, and safe to repeat (documents are matched by title):

```bash
docker compose exec backend python -m scripts.seed_knowledge
docker compose exec backend python -m scripts.index_knowledge    # calls the real embedding API
```

Only one backend instance is needed. Migrations never run inside the backend, so starting more of them cannot race on the schema; a PostgreSQL advisory lock also serialises any two `alembic` runs.

## n8n

Open http://localhost:5678, create the owner account, then follow [`n8n/README.md`](../n8n/README.md) to create the credentials (two Header Auth keys and a Slack bot token) and import the three workflows
(**Workflows -> Import from file**). The workflow files are also mounted read-only at `/workflows` inside the container. `docker compose exec n8n n8n import:workflow --separate --input=/workflows`
is an alternative, but credentials still have to be selected in the editor either way.

Inside Compose, n8n reaches the API at `http://backend:8000` (written in the workflows), never `localhost`. n8n does not receive the database password or any API key, and
`N8N_BLOCK_ENV_ACCESS_IN_NODE=true` stops workflows from reading its environment at all. Secrets are n8n credentials. Anyone who can edit a workflow can use those credentials from it, so
keep n8n editor access to people you trust.

## Running the tests in Docker

```bash
docker compose up -d database
docker compose exec database createdb -U itsm itsm_test      # once
docker compose --profile test run --rm backend-test
```

The tests drop and recreate tables, but only in the separate `itsm_test` database.

## Persistence and cleanup

Data lives in two named volumes: `postgres_data` (tickets, knowledge, audit trail) and `n8n_data`
(workflows, credentials, settings).

| Command | Effect on data |
|---|---|
| `docker compose stop` / `start` / `restart` | none |
| `docker compose down` | removes containers and the network; **volumes are kept** |
| `docker compose up --build` | rebuilds images; **volumes are kept** |
| `docker compose down -v` | **deletes both volumes: every ticket and all n8n credentials. Not a routine cleanup.** |

Changing `POSTGRES_PASSWORD` in `.env` does not change the password inside an existing
`postgres_data` volume. Changing `N8N_ENCRYPTION_KEY` after n8n has stored credentials makes n8n
refuse to start or fail to decrypt them; restore the original key.

## Troubleshooting

- **`required variable POSTGRES_PASSWORD is missing`**: set it in `.env`.
- **Port already in use**: change `BACKEND_PORT`, `FRONTEND_PORT` or `N8N_PORT` in `.env`. A local PostgreSQL on 5432 does not conflict, because the database port is not published.
- **Dashboard shows "Cannot reach the backend"**: open it at exactly `http://localhost:<FRONTEND_PORT>`. CORS allows that single origin, so `http://127.0.0.1:3000` is refused. After changing `BACKEND_PORT`, rebuild the dashboard (`docker compose up -d --build frontend`): the API address is baked into it at build time.
- **A service stays `unhealthy`**: `docker compose logs <service>`.
- **Backend `503 database unavailable`**: check `docker compose ps database` and the password in `.env`.
- **Slack messages are not sent**: create the `ITSM Slack Bot` credential in n8n, select it on the three Slack nodes, and set their channel ([n8n/README.md](../n8n/README.md)).

## Limits to know

- This setup has not been run end to end by the author of this change: it was validated statically
  (Compose structure, setting names, ports, secrets, ignore files; see `tests/test_docker_config.py`).
  Run `bash scripts/verify_docker.sh --restart` and the commands above to confirm it on your machine.
- **`frontend/package-lock.json` is required and is not committed yet.** The dashboard build uses `npm ci` only (no fallback to `npm install`, which would
  resolve versions afresh) and stops with an explanation if the file is missing. Generate it once with `cd frontend && npm install`, commit it, then build.
- Image tags are pinned to major/minor versions, not digests. Confirm `N8N_IMAGE_TAG` matches the n8n version your workflows were built on.
- Sign-in is by password only (no multi-factor), over plain HTTP on localhost; use HTTPS and `SESSION_COOKIE_SECURE=true` before exposing it anywhere else.
- Application containers have no read-only root filesystem; backend and dashboard drop all Linux capabilities and run as non-root users.
