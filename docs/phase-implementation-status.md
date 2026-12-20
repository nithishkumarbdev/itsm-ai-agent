# Phase implementation status

This page is the single source of truth for how complete each of the 15 phases is. It was written by auditing and repairing the actual repository, not from the phase prompts.

## How to read the status

A phase counts as **COMPLETE** only when its implementation exists **and its behaviour has been verified by execution**. Values: `COMPLETE`, `PARTIALLY COMPLETE`, `BROKEN`, `NOT IMPLEMENTED`, `DEFERRED`, `NOT APPLICABLE`.

**Nothing below is marked COMPLETE, and that is deliberate.** The environment this repair was done in had no network, no PostgreSQL, no Docker, no GitHub runner, no AWS access, and no way to install Python or Node packages, so most test modules could not even be imported
(they need `pydantic`, SQLAlchemy, FastAPI, `httpx`, `anthropic`, `alembic`). The PostgreSQL-backed suite has therefore never been executed by me: its results are **unknown, not failing**.
Each PARTIALLY COMPLETE phase is implemented and has tests; it becomes COMPLETE when the verification named in its row is done. For most of them that is one command: `pytest` against PostgreSQL (see [Testing and evaluation](testing-and-evaluation.md)), which CI also runs on every pull request.

## What was actually executed

| What | Result |
|---|---|
| Python compile of `app/`, `scripts/`, `migrations/`, `tests/`; static undefined-name analysis of all of it | passes; 0 undefined names |
| Frontend source type-checked with the real `tsc` in strict mode, third-party types stubbed | clean (React and Vitest types are stubs, so this checks our own identifiers and types, not React usage) |
| Guardrail policy / chunking / evaluation metrics / providers (pure functions) | 42 / 18 / 15 / 21 passed (1 more fails only because `pydantic` is not installed) |
| Password hashing, token hashing, roles, lockout rules (`test_security_primitives.py`) | 29 passed, plus 12 deliberate sabotages all caught |
| Migrations versus models, read as source (`test_migrations_static.py`) | 20 passed |
| Every route is public, key-protected or behind sign-in; writes declare a permission; no identity read from a request body (`test_route_protection.py`) | 10 passed, plus 15 deliberate changes caught |
| n8n workflow export validation, incl. no environment access and no webhook URL | 22 passed, plus 11 deliberate changes caught |
| Docker / CI-workflow / AWS static tests | 26 / 31 / 43 passed |
| `deploy.sh` control flow against stand-in `docker`, `aws`, `curl` | 20 passed, including "never reported as success" and "restore the previous release" |
| Secret scanner and its tests; repository scan | 30 passed; no secrets found in 225 files |
| Documentation drift tests (settings, routes, migrations, events, links, phases) | 29 passed |
| Regression gate (real `baseline.py`, one import stubbed) | 14 passed |
| Workflow hand-over and unexpected-error safety net (real `workflow.py` and `lifecycle.py`, stand-in database) | 19 passed |
| **Total executed and passing** | **389 test cases** across those suites (each counted once) |
| **Not executed anywhere:** the PostgreSQL-backed backend suite (including the new sign-in, tool-endpoint and migration tests), the Alembic migrations on a real database, any real LLM or embedding call, the frontend install, tests and build, any Docker build or start, any GitHub Actions run, any live n8n or Slack, any AWS call | — |

## The 15 phases

| # | Phase | What exists | Executed evidence | Status | What would make it COMPLETE |
|---|---|---|---|---|---|
| 1 | FastAPI + PostgreSQL foundation | `app/main.py`, `/health`, generic error handlers; **schema by Alembic migrations** (baseline that adopts existing databases, users/sessions); **password sign-in, server-side sessions, CSRF, two roles** | Migrations equal the models (20 static tests); every route classified (10); security primitives (29); none run against PostgreSQL | PARTIALLY COMPLETE | `pytest` and `alembic upgrade head` against PostgreSQL pass |
| 2 | Ticket lifecycle + audit | `app/lifecycle.py` (only code that changes status), `app/audit.py`. **A completed run now ends in `awaiting_human`**, not `processing`; unexpected errors hand the ticket over with a `processing_failed` event | 19 stand-in checks of the real workflow code, incl. concurrency and mutation checks | PARTIALLY COMPLETE | Database tests (`test_lifecycle`, `test_audit`, `test_failures`, `test_process_handover`) pass |
| 3 | LLM classification | Anthropic client, output validated against fixed enums, fail-safe to `awaiting_human` | Code read; **never run against a real provider** | PARTIALLY COMPLETE | Suite passes, and one real classification is observed |
| 4 | Deterministic routing | Fixed category-to-team table; the LLM cannot choose the team | Code read; tests need pydantic | PARTIALLY COMPLETE | Suite passes |
| 5 | Knowledge base | Documents API (writes are **admin-only**), chunking, seed script | Chunking: 18 passed | PARTIALLY COMPLETE | Suite passes; seed runs against PostgreSQL |
| 6 | RAG retrieval | `float8[]` embeddings, exact cosine, active-only, model/dimension check, min score; idempotent indexing | Code read; embedding provider **never called** | PARTIALLY COMPLETE | Suite passes; retrieval quality measured on real data |
| 7 | Grounded resolution | Citations restricted to retrieved chunks, backend re-check, no evidence means no resolution | Code read; never run against a real provider | PARTIALLY COMPLETE | Suite passes; one real resolution observed |
| 8 | Guardrails | Policy: unsafe text > security > ungrounded > passed. **Not implemented:** auto-resolution eligibility | Policy: 42 pure tests passed | PARTIALLY COMPLETE | Suite passes |
| 9 | Controlled tools | Five allow-listed tools, one executor. **A signed-in person runs them through `POST /tickets/{id}/tools/{name}`; the actor comes from the session and the audit names the person.** The processing pipeline runs none (deliberately) | Tests written (`test_tools_http.py`); not run | PARTIALLY COMPLETE | Suite passes; decide whether the pipeline should ever run tools |
| 10 | Evaluation | 43-case dataset, runner, metrics, report, gate (a direction bug was fixed). **No baseline is committed: blocked**, a baseline can only be measured by running the evaluation against PostgreSQL | Metrics 15, providers 21, gate 14; the evaluation was **never run** | PARTIALLY COMPLETE | Run it, review the 43 results, commit `evaluation/baselines/v1-deterministic.json` |
| 11 | Operations dashboard | React/TypeScript/Vite; **sign-in screen, session handling, CSRF header, role-dependent controls**; no fake data. **`package-lock.json` is missing: blocked** (needs network); Docker and CI now require it | Strict type check of the source; new client and sign-in tests written; **never installed, built or run** | PARTIALLY COMPLETE | `npm install`, commit the lock file; `npm test` and `npm run build` pass |
| 12 | n8n integration | Three workflows. **No `$env` access, environment blocked in n8n; secrets (integration key, webhook key, Slack bot token) are n8n credentials** | 22 export checks; **never imported into a live n8n**; Slack never tested; the pinned version (1.78.1) is old and **not upgraded: blocked** (needs a live n8n; plan in [n8n integrations](n8n-integrations.md)) | PARTIALLY COMPLETE | Import and run end to end on a current, supported n8n version |
| 13 | Docker + Compose | Images, `compose.yaml` with a **one-shot `migrate` service the backend waits for**, health-gated startup, non-root users | 26 static tests; **never built or started** | PARTIALLY COMPLETE | `docker compose up --build` and `scripts/verify_docker.sh --restart` pass |
| 14 | GitHub Actions CI/CD | `ci.yml` (migration check, lockfile requirement, sign-in smoke test), `release.yml`, secret scanner | 31 static tests; **never run on GitHub** | PARTIALLY COMPLETE | A real run goes green on a pull request |
| 15 | AWS deployment | CloudFormation, Compose override (incl. migrate), deploy/rollback/backup/restore scripts, OIDC workflow | 43 + 20 static tests. **No AWS resource exists; no identity was verified** | DEFERRED | Approval of the plan and cost, then provisioning and verification |

## Defects fixed during the audits and this repair

- **n8n could read its own environment, which holds the encryption key** (`N8N_BLOCK_ENV_ACCESS_IN_NODE=false` plus `$env` in expressions, and the Slack webhook URL in the container environment). Now blocked, with no `$env` anywhere, and Slack through a credential-backed node.
- **The API and dashboard had no authentication.** Added sign-in, sessions, CSRF, roles, a bootstrap CLI with no default account, and tests.
- **`create_all` at startup (and in three scripts) could not alter existing tables.** Replaced by Alembic, with a baseline that adopts existing databases and refuses to guess when one has drifted.
- **A finished ticket stayed in `processing`**, looking like a stuck job and blocking a re-run. It now ends in `awaiting_human`.
- **Unexpected errors stranded tickets in `processing`.** They are now handed to a person with an audit event.
- **`deploy.sh` could report a failed deployment as a success** (bash ignores `set -e` inside a function called from `if`), and its health wait relied on `up --wait`.
- **The regression gate treated a rising false-positive rate as an improvement.**
- The README quickstart used `tickets/1/...`, but ticket ids are UUIDs; it now signs in and captures the real id.
- `deploy.yml` was not valid YAML; the n8n Slack nodes used a secret URL; the frontend install fell back to `npm install`.
