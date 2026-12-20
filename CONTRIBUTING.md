# Contributing

Keep changes small, tested and explained. Setup is in [docs/development-setup.md](docs/development-setup.md); the design is in
[docs/architecture.md](docs/architecture.md).

## Before you open a pull request

1. **Run the tests** against a PostgreSQL database whose name ends in `_test`:
   `TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/itsm_test pytest`
   Frontend: `cd frontend && npm ci && npx tsc -b && npm test && npm run build`.
2. **Run the scanner:** `python scripts/scan_secrets.py`. Never commit `.env`, keys, passwords, webhook URLs or n8n encryption keys.
3. **If you touch the AI pipeline,** run the evaluation (`python -m scripts.run_evaluation`) and compare with the baseline if one exists.
4. **Update the docs** that describe what you changed. `tests/test_docs.py` fails if a setting or route is undocumented.

CI runs all of this on the pull request, and the **CI result** check must pass.

## Rules this codebase relies on

- A ticket's status changes only through `app/lifecycle.py`.
- The model proposes; deterministic code decides. Do not let model output choose a team, a status or an action, and do not move business logic into n8n or the dashboard.
- Anything that fails or is blocked leaves the ticket with a person and writes an audit event. Never return success for a failed step.
- Ticket text and retrieved text are untrusted data. Do not log them, and never put exception messages into the audit trail.
- Schema changes go through an Alembic migration (`alembic revision --autogenerate`), reviewed by hand, never an edit of an applied one. The application and the scripts never create or alter tables ([docs/database-and-migrations.md](docs/database-and-migrations.md)).
- Every new route must be consciously public, key-protected or behind sign-in, and a write must declare the permission it needs (`tests/test_route_protection.py` fails otherwise). An identity or a role is never taken from a request body.
- Tests must verify behaviour. Do not weaken an assertion to make a change pass; if an expectation is genuinely wrong, say so in the pull request.
- Add a dependency only with a clear reason; prefer the standard library and what is already installed.

## Commits and branches

No convention is enforced. Prefer one logical change per commit with a message that says why. Do not rewrite shared history.
