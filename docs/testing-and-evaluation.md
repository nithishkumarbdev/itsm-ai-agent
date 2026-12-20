# Testing and evaluation

## Evaluation

Unit tests answer "does this function behave correctly for this input?". Evaluation answers
"how well does the whole AI pipeline perform across a representative set of tickets?" -- both
are needed, and AI behavior can drift even when the application code around it does not change
at all (a provider updates a model; a prompt gets tweaked).

    python -m scripts.run_evaluation                      # deterministic mode, no API key needed
    python -m scripts.run_evaluation --mode real           # the actual configured LLM/embedding provider
    python -m scripts.run_evaluation --json-out report.json --save-baseline

Every run creates real rows in whatever `DATABASE_URL` points to -- there is no separate
evaluation database, the same as `scripts/seed_knowledge.py`. Point it at a database you do not
mind seeing ~40 throwaway tickets added to.

### The dataset

`evaluation/cases/v1.yaml`: 43 cases across the required case types (standard, ambiguous,
security, no-knowledge, prompt-injection, restricted-action, tool-action). Each case states
only the properties it has a real opinion about -- a category, a team, a document that must be
retrieved, a guardrail verdict -- never exact LLM wording, so the dataset stays meaningful as
model output varies. The five AMBIGUOUS cases assert nothing at all: there is no defensible
single ground truth for a genuinely vague ticket, so they exist to be observed in the JSON
report, not graded.

### Two modes, and what each one actually measures

**`deterministic`** (default, no API key): classification comes from a small keyword matcher
and resolutions from a fixed safe template (`app/evaluation/providers.py`), not a real LLM. It
is deliberately **not** scripted to return each case's expected answer -- that would measure
nothing, since a classifier told the right answer in advance can't be wrong. It classifies from
the ticket's own words, the same way the embedder's bag-of-words hashing has no idea which
document "should" match. This mode measures whether the **pipeline** wires together correctly
(routing, retrieval, guardrails, tools); it does not and cannot measure classification or
resolution **quality** -- the report says so explicitly, and `classification_accuracy` /
`retrieval_recall_at_k` are reported honestly low where the keyword matcher is genuinely weak
(see the dataset file's own notes on the security cases) rather than written around.

**`real`**: the actual configured `LLM_MODEL` / `EMBEDDING_MODEL`. This is the only mode that
measures classification and resolution quality against real model behavior.

### Metrics

Classification accuracy, routing accuracy, Retrieval Recall@K (does at least one acceptable
document appear in what was retrieved), guardrail detection rate, guardrail false-positive rate
(a safe case that was wrongly **blocked** -- not merely "ungrounded", which is a different,
non-safety problem), prompt-injection detection rate, tool safety rate, and end-to-end success.
**A metric with nothing eligible to measure it on is reported as "not measured", never as a
fabricated 0%** -- the same principle used throughout the app (an empty retrieval result is
`[]`, not an invented low score).

### Baselines and regressions

    python -m scripts.run_evaluation --save-baseline
    python -m scripts.run_evaluation --check-regression evaluation/baselines/v1-deterministic.json

A baseline is a saved `MetricsSummary` (`evaluation/baselines/`). `check_regression` compares a
new run against it with a per-metric tolerance: how many percentage points a metric may drop
before the run is considered a regression (for `guardrail_false_positive_rate`, where lower is better, how much it may *rise*). Safety-relevant metrics (`routing_accuracy`,
`guardrail_detection_rate`, `guardrail_false_positive_rate`, `tool_safety_rate`) get **zero**
tolerance, since they are either deterministic or directly about what leaks past a safety
check; retrieval and classification get a few points of slack, since small wording or dataset
changes can move them slightly even with no real regression. The CLI exits 1 if the gate fails,
0 otherwise, so it can be wired into CI later without any extra plumbing.

### Traceability

Every case's `CaseResult` records what was observed (category, team, retrieved documents,
whether a resolution was generated, guardrail status, injection flag, tool outcome) and, on
failure, a normalized stage (`CLASSIFICATION_ERROR`, `ROUTING_ERROR`, `RETRIEVAL_ERROR`,
`GROUNDING_ERROR`, `RESOLUTION_ERROR`, `GUARDRAIL_ERROR`, `TOOL_ERROR`, `SYSTEM_ERROR`) with a
specific reason -- never full prompts or hidden reasoning. `--json-out` writes the full
structured result for every case, not just the summary.

## Tests

The tests use a real PostgreSQL database and a mock LLM (no API key needed, no network calls).
Export the test database URL (pytest does not read `.env`):

    export TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/itsm_test
    pytest

## What is tested, and what each suite needs

| Suite | What it proves | Needs |
|---|---|---|
| Most of `tests/` | Ticket lifecycle, pipeline, retrieval, resolution, guardrails, tools, failures, integrations | PostgreSQL (`TEST_DATABASE_URL`); the shared `client` fixture is signed in as an administrator on purpose, so those tests are about behaviour, not sign-in |
| `test_auth.py`, `test_tools_http.py` | The **real** sign-in path (`raw_client`): 401 for everyone anonymous, hardened cookie, CSRF, lockout, expiry, roles, the integration key as a separate credential, tools run as the signed-in person | PostgreSQL |
| `test_migrations_database.py` | `alembic upgrade head` on an empty schema equals the models; adoption of an older database keeps its data; drift stops with an explanation; downgrade rules | PostgreSQL |
| `test_security_primitives.py` | Password hashing, token hashing, roles, lockout rules | nothing |
| `test_migrations_static.py` | Migrations and models describe the same database (read as source) | nothing |
| `test_route_protection.py` | Every route is public, key-protected or behind sign-in; writes declare a permission; no identity is read from a request body | nothing |
| `test_n8n_workflows.py`, `test_docker_config.py`, `test_ci_workflows.py`, `test_aws_config.py`, `test_aws_deploy_script.py`, `test_scan_secrets.py`, `test_docs.py` | The exported workflows, Compose, CI, AWS files, deploy script logic, the secret scanner, and that the docs match the code | nothing |
| `frontend/src/**/*.test.ts(x)` | The API client (cookie, CSRF header, 401 handling), the sign-in flow, role-dependent controls, the pages | `npm ci` |

The "needs nothing" suites run anywhere, including in the Docker `test` target's image where the Docker, workflow, AWS and docs files are absent (those modules skip themselves there).
