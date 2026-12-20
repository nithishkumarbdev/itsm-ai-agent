# ITSM AI Agent

**Intelligent Ticket Triage & Safe Resolution**: AI automation applied to internal IT operations (ITSM).

The system takes an incoming IT support ticket, classifies it with an LLM, routes it to a team with deterministic rules, retrieves evidence from the company's own
knowledge base, drafts a **grounded** resolution suggestion, checks it with guardrails, and records every step in an audit trail. A person always reviews the outcome.
The model proposes; deterministic backend code decides.

## The problem

IT tickets arrive as free text from many channels. Someone has to read each one, work out what it is, find the right procedure, and decide who handles it, while
avoiding unsafe advice (for example "disable the firewall") and keeping a record of why. This project automates the reading, routing and evidence-finding, and keeps
the decisions, the safety checks and the accountability in testable code.

## What it does

- **Intake** from the dashboard, the API, or external sources through n8n (idempotent: a retried event never creates a second ticket).
- **Classification** into a fixed set of categories, priorities, urgency and impact, with the output validated before it is saved.
- **Deterministic routing**: category to team through a fixed table. The model never chooses the team.
- **Knowledge base and RAG**: internal documents are chunked and embedded; retrieval returns traceable evidence or nothing.
- **Grounded resolution**: a suggestion is kept only if every source it cites was actually retrieved.
- **Guardrails**: unsafe text, security tickets and ungrounded results are blocked or flagged for review.
- **Audit trail** of every step, with failures recorded and never reported as success.
- **Evaluation**: a 43-case dataset, metrics and a regression gate that runs in CI.
- **Operations dashboard** (React) that displays backend data and lets operators change status.

## Status, honestly

| Area | State |
|---|---|
| Application code (phases 1 to 12) | Implemented, with an extensive test suite (about 800 cases) that needs PostgreSQL. **That suite has not been executed by the audit that produced these docs**; its result is unknown. |
| Docker and Compose | Written and statically checked. **Never built or started.** |
| GitHub Actions CI/CD | Written and statically checked. **Never run on GitHub.** |
| AWS deployment | **Planned, not deployed.** No AWS resource exists. |
| n8n workflows | Export validated. **Never run in a live n8n; Slack never tested.** |
| Authentication on the dashboard and API | Implemented (password sign-in, server-side sessions, CSRF protection, `admin` and `operator` roles). **Never run end to end**: it needs PostgreSQL and a browser. No multi-factor sign-in; keep the stack off the public internet. |
| Database migrations | Alembic, written and checked against the models without a database. **Never executed against PostgreSQL.** |
| Running tools | A signed-in person can run an allow-listed tool through an API endpoint (the actor comes from the session). The processing pipeline runs none, and auto-resolution is **not implemented**: a person always acts. |

Details and the evidence for each of the 15 phases: [docs/phase-implementation-status.md](docs/phase-implementation-status.md).
Highest readiness level the evidence supports today: **ready for local development** (the code, tests, setup and documentation are in place). **Demonstration and portfolio presentation** follow the verification pass listed under Roadmap, because nothing has yet been run end to end. It is **not** ready for production use.

## Architecture

```text
 n8n ──► FastAPI ──► PostgreSQL            Dashboard (React) ──► FastAPI
 (external      │       tickets · audit_events · knowledge_documents · knowledge_chunks
  sources)      ├──► LLM (Anthropic): classify, then suggest a resolution
                ├──► Embeddings (OpenAI-compatible): index and search the knowledge base
                └──► Guardrails ──► awaiting_human (a person reviews), plus an audit event for every step
```

How a ticket flows, who is responsible for what, and the design decisions: [docs/architecture.md](docs/architecture.md).

## Quickstart

### With Docker (the intended way)

```bash
(cd frontend && npm install)   # once: creates frontend/package-lock.json, which must be committed (builds use `npm ci` only)
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD (letters and digits) and N8N_ENCRYPTION_KEY (python -c "import secrets; print(secrets.token_hex(32))")
docker compose up --build        # the one-shot `migrate` service builds the schema first, then everything starts
```

There is **no default account**. Create the first administrator (the password is asked for without echo):

```bash
docker compose run --rm backend python -m scripts.manage_users create --username YOU --role admin
```

Dashboard http://localhost:3000 (sign in with that account), API http://localhost:8000/docs, n8n http://localhost:5678. Without AI keys the stack runs, and processed tickets go to `awaiting_human`
(add `LLM_MODEL`, `LLM_API_KEY`, `EMBEDDING_MODEL`, `EMBEDDING_API_KEY` for real classification and retrieval). Then load the knowledge base:

```bash
docker compose exec backend python -m scripts.seed_knowledge
docker compose exec backend python -m scripts.index_knowledge     # calls the real embedding API
```

Verify the stack (health, sign in, create a ticket, n8n to backend, persistence across stop/start): `VERIFY_USERNAME=YOU VERIFY_PASSWORD=... bash scripts/verify_docker.sh --restart`.
Details, persistence and what is safe to delete: [docs/docker-and-local-deployment.md](docs/docker-and-local-deployment.md).

### Without Docker

Python 3.11+, PostgreSQL: [docs/development-setup.md](docs/development-setup.md).

### Try it

The easiest way is the dashboard. From a terminal, sign in once (the session cookie is kept in `jar.txt`; state-changing requests also need the CSRF token):

```bash
CSRF=$(curl -s -c jar.txt -X POST http://localhost:8000/auth/login -H "Content-Type: application/json" \
  -d '{"username":"YOU","password":"YOUR PASSWORD"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["csrf_token"])')
ID=$(curl -s -b jar.txt -H "X-CSRF-Token: $CSRF" -X POST http://localhost:8000/tickets -H "Content-Type: application/json" \
  -d '{"source":"web","requester":"user@example.com","title":"VPN not connecting","description":"I cannot connect to the company VPN from home."}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
curl -s -b jar.txt -H "X-CSRF-Token: $CSRF" -X POST http://localhost:8000/tickets/$ID/process   # classify, route, retrieve, suggest, check
curl -s -b jar.txt http://localhost:8000/tickets/$ID/events                                        # what happened, step by step
```

## Tests and evaluation

```bash
TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/itsm_test pytest        # database name must end in _test
cd frontend && npm ci && npx tsc -b && npm test && npm run build
python -m scripts.run_evaluation --mode deterministic          # needs DATABASE_URL; creates throwaway tickets
```

Suite layout, mock providers, the evaluation dataset, metrics and the regression gate (no baseline is committed yet): [docs/testing-and-evaluation.md](docs/testing-and-evaluation.md).

## Documentation

| Topic | Page |
|---|---|
| Architecture and decisions | [docs/architecture.md](docs/architecture.md) |
| Setup for development | [docs/development-setup.md](docs/development-setup.md) |
| Every setting | [docs/configuration.md](docs/configuration.md) |
| API reference | [docs/api-reference.md](docs/api-reference.md) |
| Ticket lifecycle, classification, routing | [docs/ticket-pipeline.md](docs/ticket-pipeline.md) |
| Knowledge base, retrieval, resolution | [docs/ai-and-rag.md](docs/ai-and-rag.md) |
| Guardrails and controlled tools | [docs/guardrails-and-tools.md](docs/guardrails-and-tools.md) |
| Database, migrations, backup | [docs/database-and-migrations.md](docs/database-and-migrations.md) |
| Dashboard | [docs/dashboard.md](docs/dashboard.md) |
| n8n integrations | [docs/n8n-integrations.md](docs/n8n-integrations.md) (workflow setup: [n8n/README.md](n8n/README.md)) |
| Docker and local deployment | [docs/docker-and-local-deployment.md](docs/docker-and-local-deployment.md) |
| CI/CD | [docs/github-actions.md](docs/github-actions.md) |
| AWS deployment (planned) | [docs/aws-deployment.md](docs/aws-deployment.md) |
| Security and privacy | [docs/security-and-privacy.md](docs/security-and-privacy.md), [SECURITY.md](SECURITY.md) |
| Operations and troubleshooting | [docs/operations-and-troubleshooting.md](docs/operations-and-troubleshooting.md) |
| Phase-by-phase status | [docs/phase-implementation-status.md](docs/phase-implementation-status.md) |
| Contributing, changelog | [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md) |

## Known limitations

- Password sign-in only (no multi-factor, no single sign-on) and no rate limiting beyond the account lock; the sign-in has not yet run end to end. Keep the stack off the public internet.
- Migrations exist but have not run against a real PostgreSQL yet ([docs/database-and-migrations.md](docs/database-and-migrations.md)); adopting an existing database needs a backup and a rehearsal.
- A person reviews every suggestion; the guardrail blocklist is a short phrase list, not a content classifier.
- Retrieval scans every active chunk (fine for a small knowledge base); the default relevance threshold is unvalidated.
- Ticket text and evidence are sent to the AI providers ([docs/security-and-privacy.md](docs/security-and-privacy.md)).
- Single-host design; no high availability.

## Roadmap

Run the verification pass: commit `frontend/package-lock.json`, `pytest` on PostgreSQL (including the migration and sign-in tests), `docker compose up --build` with `scripts/verify_docker.sh`, one real CI run, and a live n8n import.
Then, if the project continues: a committed evaluation baseline (it needs a database to measure), multi-factor sign-in, and the AWS deployment (approval pending).

## Licence

**No licence has been selected.** Until the owner chooses one, the default is "all rights reserved". Choosing a licence is the owner's decision; add a `LICENSE` file and update this section.
