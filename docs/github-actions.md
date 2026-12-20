# GitHub Actions CI/CD

Every pull request, and every push to `main`, runs the checks below. A version tag additionally publishes the backend image.

```text
 pull request / push to main
              │
   ┌──────────┼───────────┬───────────┬───────────┬──────────┐   (all in parallel)
   ▼          ▼           ▼           ▼           ▼          ▼
 backend   frontend   evaluation     n8n       docker    security
 tests     types,     (deterministic) export   config,    secrets,
 + Postgres tests,    + regression   checks    build,     dependency
           build      gate                     smoke test audits
   └──────────┴───────────┴─────┬─────┴───────────┴──────────┘
                                ▼
                           CI result  ──► pass: eligible to merge · fail: fix and push again

 tag vX.Y.Z ──► the same CI ──► publish backend image to GHCR      (nothing is deployed)
```

| Workflow | File | Runs on |
|---|---|---|
| CI | `.github/workflows/ci.yml` | pull requests, pushes to `main`, manual run, and as the first step of a release |
| Release | `.github/workflows/release.yml` | pushing a tag `vMAJOR.MINOR.PATCH` |

Superseded runs of the same pull request are cancelled; runs on `main` and releases never are.
No repository secret is needed. Pull requests from forks run with a read-only token and no secrets,
and `pull_request_target` is not used.

## What each job checks

| Job | What runs | What it proves |
|---|---|---|
| Backend tests | A throwaway PostgreSQL 16 service; first `alembic upgrade head` on an empty database followed by `python -m scripts.check_schema` (the migrations must equal the models), then `pytest`; test report uploaded | The full suite passes with the mock LLM and mock embedder (no AI key, no AI network call), and the migrations alone build the complete schema |
| Frontend | Requires `frontend/package-lock.json`, then `npm ci`, `npx tsc -b`, `npm test`, `npm run build`, and a second build proving `VITE_API_BASE_URL` is compiled in | The install is exactly the locked one (no `npm install` fallback), the TypeScript compiles, the tests pass, the bundle builds |
| AI evaluation | `alembic upgrade head`, then `python -m scripts.run_evaluation --mode deterministic` plus the Phase 10 regression gate when a baseline exists; report uploaded for 30 days | The pipeline completes on the 43-case dataset and has not regressed against the baseline |
| n8n | `pytest --noconftest tests/test_n8n_workflows.py` | The exported workflow files are valid, fully connected and secret-free. It does **not** run a workflow; that needs a live n8n |
| Docker | `docker compose config --quiet`, `docker compose build`, `docker compose up -d` (the one-shot migration runs first), a throwaway user created with `manage_users`, then `scripts/verify_docker.sh --restart` | The Compose file is valid, both images build, no `.env` is in them, the migration and every service become healthy, an anonymous request gets 401, sign-in works, n8n reaches the backend, and a ticket survives stop/start |
| Security | `scripts/scan_secrets.py`, `pip-audit`, `npm audit` | No recognisable committed secret; no known advisory in runtime Python dependencies, or high/critical advisory in shipped npm dependencies |
| CI result | fails unless every job above succeeded | The single check to require |

The Docker job generates random, masked throwaway values for `POSTGRES_PASSWORD` and `N8N_ENCRYPTION_KEY`
on each run; nothing is committed. It runs `docker compose down -v` at the end, which is only acceptable
because the runner is discarded; do not copy that habit to your own machine.

## Run the same checks locally

```bash
# Backend (needs PostgreSQL; the database name must end in _test)
pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/itsm_test pytest

# Frontend
cd frontend && npm ci && npx tsc -b && npm test && npm run build && cd ..

# Evaluation (needs DATABASE_URL; creates throwaway tickets in that database)
python -m scripts.run_evaluation --mode deterministic --json-out evaluation-report.json

# n8n export validation (no database needed)
pytest --noconftest tests/test_n8n_workflows.py

# Docker (needs POSTGRES_PASSWORD and N8N_ENCRYPTION_KEY in .env, see [Docker and local deployment](docker-and-local-deployment.md))
docker compose config --quiet && docker compose build && docker compose up -d --wait
bash scripts/verify_docker.sh --restart

# Security
python scripts/scan_secrets.py
pip-audit -r requirements.txt
(cd frontend && npm audit --omit=dev --audit-level=high)
```

## The evaluation regression gate needs a baseline

`evaluation/baselines/` contains no baseline yet (see [its README](../evaluation/baselines/README.md)), so today the evaluation job only proves
the pipeline completes, and it says so in a warning annotation. To activate the gate: open
**Actions -> CI -> Run workflow**, tick **save_baseline**, download the `evaluation-report` artifact, and commit
`evaluation/baselines/v1-deterministic.json`. From then on every run is compared with it. Tolerances are in
`app/evaluation/baseline.py` (safety metrics and routing: zero; classification, retrieval and end-to-end: 5 points).

Limits of that baseline: deterministic mode uses a keyword classifier and a hashing embedder, so it detects
broken wiring, guardrails and safety rules, not model quality. Measuring real classification and retrieval
quality needs `--mode real` with your own API keys, which CI deliberately never uses.

## Publishing images (GHCR)

Pushing a tag such as `v1.0.0` runs the full CI on that commit; only if it passes does the backend image get built,
checked (`import app.main`), and pushed using the built-in `GITHUB_TOKEN`. That job is the only one with
`packages: write`. The tag must point at a commit already on `main`.

```bash
git tag v1.0.0 && git push origin v1.0.0
docker pull ghcr.io/<owner>/<repo>/backend:v1.0.0      # owner and repo in lower case
```

Each release gets a version tag and a `sha-<commit>` tag, and the digest appears in the run summary. There is no
`latest` tag. GHCR packages are private by default; change the package's visibility on GitHub if you want others to pull.
The **frontend image is not published**: its API address is compiled in at build time (`VITE_API_BASE_URL`), so an image
built in CI could only point at `localhost`. Publish it in Phase 15, built with the real API address.

## Recommended repository settings (not active until you set them)

Workflows do not enable these; they are repository settings:

- Protect `main`: require a pull request, and require the status check **CI result** to pass before merging.
- Turn on **secret scanning** and **push protection**, and **Dependabot alerts** (Settings -> Code security). `scan_secrets.py` only recognises common credential formats.
- Under Settings -> Actions, set the default workflow token to read-only.
- `.github/dependabot.yml` opens weekly update pull requests for Actions, pip, npm and the Dockerfiles; each runs the normal CI.

## Known limits

- The workflows have not been run on GitHub. They were validated statically (`tests/test_ci_workflows.py`) and every command was checked against the repository, but only a real run proves them. The first run may expose problems, most likely in the Docker job, which depends on Phase 13 having been run once.
- Actions are referenced by major version (`actions/checkout@v6`, ...), not pinned to commit SHAs, and only first-party `actions/*` are used. Dependabot keeps them current. Pinning to SHAs is a worthwhile hardening step once you can look the SHAs up.
- No Python linter or type checker is configured in the project, so none runs. Migrations are checked twice: a CI step runs `alembic upgrade head` on an empty database and then `python -m scripts.check_schema`, and `tests/test_migrations_database.py` covers adoption of an existing database. Neither has run on GitHub yet.
- **`frontend/package-lock.json` is not committed yet, so the frontend and security jobs fail on purpose** with an explanation: CI installs only with `npm ci` from the lock file (there is no `npm install` fallback). Run `npm install` in `frontend/` once and commit the file; npm caching then works too.
- The workflows assume the default branch is `main`.
- `pip-audit` is installed unpinned at run time, and audits only `requirements.txt` (runtime), not test tooling.
