# Changelog

There are **no release tags and no Git history** in the audited copy, so this log is reconstructed from the project's documentation and phase deliveries,
not from commits. Versions are phase milestones (the application reports `0.16.0`). Nothing here is a claim that a phase was run end to end: see
[docs/phase-implementation-status.md](docs/phase-implementation-status.md).

## 0.16.0 - final repair

### Security
- **Authentication and authorisation.** Every endpoint except `/health`, `/auth/login` and `/integrations/*` needs a signed-in user. Password sign-in (scrypt), server-side sessions in an HTTP-only SameSite cookie (only a hash is stored), CSRF token on every state-changing request, account lock after five failures, roles `admin` and `operator`. Users are created with `python -m scripts.manage_users`; there is no default account and no HTTP route that creates one.
- **n8n can no longer read its environment.** `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, no `$env` in any workflow, and the Slack webhook URL is gone: Slack posts through a credential-backed Slack node. n8n receives only what it needs.
- Tools run as the signed-in person over HTTP (`POST /tickets/{id}/tools/{name}`); a client cannot choose an actor, and the audit names the person.

### Changed
- **Schema by Alembic** (`migrations/`, revisions `0001` baseline that adopts existing databases and `0002` users/sessions). The application and the scripts no longer create or alter tables; Compose runs the migration as a one-shot service before the backend; a startup log line says when the schema is behind. `scripts/check_schema.py` compares the database with the models.
- **A completed processing run now ends in `awaiting_human`** (it stayed in `processing`, which looked like a stuck job and blocked a re-run). About 25 test expectations changed accordingly; `tests/test_process_handover.py` is new.
- The frontend installs only with `npm ci` from `package-lock.json` (Docker and CI fail with an explanation if it is missing; the file still has to be generated and committed).
- `deploy.sh` and `verify_docker.sh` poll health with `docker inspect` instead of `up --wait`; the verify script signs in.
- The dashboard has a sign-in screen, sends the cookie and the CSRF token, returns to sign-in when a session ends, and shows knowledge-base controls to administrators only.

### Fixed
- Unexpected errors no longer strand a ticket in `processing`.
- The README quickstart used `tickets/1/...`; ticket ids are UUIDs.
- A mixed `deploy.sh` success/failure bug (bash ignores `set -e` in a function called from `if`), an invalid `deploy.yml`, and a regression-gate direction bug (see 0.15.0 and Phase 14).

### Not done (needs an environment this repair did not have)
Running the PostgreSQL-backed tests and the migrations, generating `package-lock.json`, the evaluation baseline, the n8n version upgrade, any live n8n/Docker/GitHub/AWS verification.

## 0.15.0 - final checkpoint

### Fixed
- An unexpected error while processing a ticket no longer leaves it stranded in `processing`: it is handed to a person with a `processing_failed` audit event (exception type only) and the error still propagates. Four existing expectations in `tests/test_failures.py` changed accordingly and three tests were added.
- `docs/database-and-migrations.md` now carries one complete idempotent upgrade script for databases created by earlier phases (the old note listed two of fourteen columns).
- CI now checks that `VITE_API_BASE_URL` is really compiled into the dashboard bundle.

### Changed
- The README is now an overview; the detailed sections moved into `docs/`.
- Removed three unused imports; application version `0.12.0` to `0.15.0`.

### Added
- `docs/` (architecture, configuration, API reference, database, security, operations, phase status), `SECURITY.md`, `CONTRIBUTING.md`, and `tests/test_docs.py`, which fails if a setting, route or model column is undocumented or a link is broken.

## Phase 15 - AWS deployment (prepared, not deployed)
CloudFormation template, Compose override, deploy/rollback/backup/restore scripts, OIDC deploy workflow, cost estimate. No AWS resource was created.

## Phase 14 - GitHub Actions CI/CD
`ci.yml` (backend, frontend, evaluation, n8n, Docker, security, final gate), `release.yml` (GHCR backend image on `vX.Y.Z` tags), Dependabot, `scripts/scan_secrets.py`.
Fixed the regression gate, which treated a rising false-positive rate as an improvement.

## Phase 13 - Docker and Compose
Backend and dashboard images (non-root), `compose.yaml` with health-gated startup and named volumes, `scripts/verify_docker.sh`.

## Phase 12 - n8n integration
Three workflows, key-protected idempotent `/integrations` endpoints, `tickets.external_event_id` with a unique `(source, external_event_id)` constraint.

## Phase 11 - Operations dashboard
React, TypeScript and Vite dashboard (overview, tickets, ticket detail, knowledge base, evaluation); `GET /tickets` filters and `GET /tickets/stats`; CORS for one origin.

## Phase 10 - Evaluation
43-case dataset (`v1`), deterministic and real modes, metrics, report, regression gate. No baseline committed.

## Phases 1 to 9
FastAPI and PostgreSQL foundation; ticket lifecycle and audit; LLM classification; deterministic routing; knowledge base; RAG retrieval; grounded resolution; guardrails and safety policy; controlled tools.
