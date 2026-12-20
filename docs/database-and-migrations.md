# Database and migrations

PostgreSQL 16, accessed through SQLAlchemy 2 with the `psycopg` driver. **The schema is created and changed only by Alembic migrations** (`migrations/`). The application never
creates or alters a table, and neither do the command-line scripts: they stop with a clear message if the database is not migrated.

## Tables

| Table | Purpose | Notable rules |
|---|---|---|
| `tickets` | One row per ticket, including its classification, assigned team, retrieved-evidence references, suggested resolution, resolution sources and `guardrail_status` | `status` is indexed. Unique `(source, external_event_id)` makes integration intake idempotent (a `NULL` event id, used by dashboard-created tickets, is exempt). `auto_resolution_eligible` is reserved and always null: that decision is not implemented. |
| `audit_events` | Append-only history of each ticket | Integer id gives a strict order. `ticket_id` is indexed and a foreign key. `event_type` is plain text, so a new event type needs no schema change. The app never updates or deletes rows. |
| `knowledge_documents` | The internal IT knowledge base | Unique `title`; `is_active` and `category` indexed; `version` increases when content changes. |
| `knowledge_chunks` | Chunks of each document with their embeddings (`float8[]`) | Unique `(document_id, chunk_index)`. Each chunk records the embedding model that produced it; a mismatch is refused at search time. |
| `users` | Dashboard accounts | Unique lower-case `username`; `password_hash` is scrypt, never the password; `role` is `admin` or `operator` (database check constraint); failed-login count and lock time. |
| `user_sessions` | Logins | Only the SHA-256 of the cookie token is stored, so a copy of the database holds no usable session. Deleted with their user. |

Ticket status is plain text: its integrity rests on `app/lifecycle.py`, the only code that changes it. Every ticket change and the audit event describing it are written in the same transaction.

Embeddings are stored as `float8[]` and compared with exact cosine similarity in Python, not with pgvector. That is simple and exact, and it is a **full scan**: every search loads all active chunks. Fine for hundreds or a few thousand chunks; move to pgvector before the knowledge base grows far beyond that.

## Migration history

| Revision | What it does |
|---|---|
| `0001` baseline | The complete schema as it stood when Alembic was introduced (the four original tables). On an empty database it creates everything. On a database created earlier by `create_all` it **adopts** it: see below. |
| `0002` users and sessions | Adds `users` and `user_sessions`. Changes nothing that exists and creates **no account**. |

`tests/test_migrations_static.py` reads the models and the migrations as source code and fails if they disagree on any column, type, nullability, index, unique, foreign-key or check constraint, so a model change without a migration is caught by every test run.

## Running migrations

```bash
alembic upgrade head              # bring the database to the latest revision (idempotent: a second run does nothing)
alembic current                   # which revision the database is at
alembic upgrade head --sql        # print the SQL instead of running it (assumes an empty database)
python -m scripts.check_schema    # read-only: does the database match the models? exit 0 = yes
```

**Docker Compose** runs `alembic upgrade head` as a one-shot `migrate` service that must finish successfully before the backend starts, so exactly one migration runs and a failed one stops the stack
before any application code touches the database. A PostgreSQL advisory lock additionally makes a second concurrent run wait. Never run migrations from several application replicas.
The backend logs an error at startup if the database is not at the latest revision.

## Fresh database

```text
empty PostgreSQL -> alembic upgrade head -> complete schema -> create the first user -> seed and index the knowledge base
```

```bash
docker compose up -d                                                      # migrates, then starts everything
docker compose run --rm backend python -m scripts.manage_users create --username YOU --role admin
docker compose exec backend python -m scripts.seed_knowledge
docker compose exec backend python -m scripts.index_knowledge             # calls the real embedding API
```

## Adopting a database that already exists

A database created by an earlier version (tables made by `create_all`, no `alembic_version` table) is **not** simply stamped as up to date: that would leave any missing column missing.
The baseline migration inspects it instead. Follow this order:

1. **Back it up** and note the row counts: `pg_dump -Fc "$DATABASE_URL" > before.dump`.
2. **Rehearse on a copy.** Restore the dump into a scratch database and run `ALEMBIC_DATABASE_URL=<scratch url> alembic upgrade head`.
3. **Run it for real:** `alembic upgrade head` (in Docker, `docker compose up -d` does it).
4. **Verify:** `python -m scripts.check_schema` reports no difference, and the row counts are unchanged.

What the baseline does to an existing table: adds any **missing nullable column**, any missing index, and the ticket uniqueness rule; creates any missing table. It **never** drops, renames, retypes or rewrites anything, so tickets, audit
events, knowledge documents and embeddings are untouched. If a column that cannot be left empty (a NOT NULL column) is missing, it **stops with an explanation and changes nothing** (the migration is one transaction):
that database has drifted and needs a person's decision, because a value for existing rows cannot be invented. A column that is nullable in the database but NOT NULL in the models is only reported as a warning, never altered.
If `check_schema` still reports differences afterwards, they are real and should be understood before going on.

## Changing the schema (developers)

1. Change the model, then `alembic revision --autogenerate -m "describe the change"`.
2. **Read the generated file**: autogenerate misses renames and data moves. Prefer backward-compatible changes (add a nullable column, then fill it, then tighten it in a later release).
3. Never edit a migration that has been applied anywhere. Add a new one.
4. `tests/test_migrations_static.py` must pass (it compares the migrations with the models), and so must `tests/test_migrations_database.py` (needs PostgreSQL).

Rolling the **application** back does not roll the **schema** back. `0002` can be downgraded; the baseline cannot (`alembic downgrade` past it raises an error, because that would drop every ticket). To undo a bad migration, restore the backup taken before it ran.

## Seed data, backups, restore

- **Knowledge base:** `python -m scripts.seed_knowledge` loads the documents in `knowledge/documents/` (matched by title, safe to repeat); `python -m scripts.index_knowledge` embeds them (calls the real embedding service, skips unchanged and inactive documents).
- **Backup:** `pg_dump -Fc "$DATABASE_URL" > itsm.dump`. In Docker: `docker compose exec -T database sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > itsm.dump`. A dump holds real ticket data and password hashes: keep it private (`*.dump` is git-ignored).
- **Restore into a scratch database first:** `createdb itsm_restore && pg_restore --no-owner -d itsm_restore itsm.dump`, check the row counts, then drop it. A backup is not verified until it has been restored.
- **Persistence:** Docker keeps the data in the named volume `postgres_data`. `docker compose down` keeps it; `docker compose down -v` **deletes** it.

## Verification status

The migration files, their agreement with the models, and what they never touch are checked by tests that run without a database. **The migrations have not been executed against a real PostgreSQL in the environment this was written in**:
`tests/test_migrations_database.py` (fresh upgrade, adoption of a legacy database with data, drift refusal, downgrade rules) and CI's "Migrations build the complete schema on an empty database" step do that, and are the first thing to run.
