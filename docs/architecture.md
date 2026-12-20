# Architecture

ITSM AI Agent turns an incoming IT support ticket into a classified, routed, evidence-backed suggestion for a person to review. The language model
only **proposes**; deterministic backend code **decides**, and everything is audited.

## What actually happens when a ticket is processed

```text
 external source ─► n8n ──(X-Integration-Key)──┐
 dashboard / API ──────────────────────────────┤
                                               ▼
                                     POST /tickets  ─►  ticket (status new) + audit "ticket_created"
                                               │
                              POST /tickets/{id}/process   (app/workflow.py)
                                               ▼
            1. new ─► processing  (committed, so no lock is held during slow calls)
            2. LLM classification ─► validated against fixed enums (invalid output is rejected)
            3. deterministic routing: category ─► team (a fixed table; the LLM never picks the team)
            4. embed the ticket text ─► retrieve evidence from the knowledge base (active documents, min score)
            5. if evidence was found: LLM resolution suggestion ─► every cited chunk must be one that was retrieved
            6. guardrails (deterministic): unsafe text > security category > ungrounded > passed
            7. re-lock the ticket, save everything and its audit events in ONE transaction
            ─► every run ends in "awaiting_human": a person reviews it (a suggestion is not a fix). A failure or block says why in the audit trail
                                               │
                                               ▼
                         dashboard (read-only view of backend data, plus operator status changes)

 Evaluation (scripts/run_evaluation.py) runs this same pipeline over a fixed dataset, alongside it.
 Controlled tools (app/tools) are run by a SIGNED-IN PERSON through one endpoint; the processing workflow does NOT call them (see below).
```

## Who is responsible for what

| Component | Responsibility | Where |
|---|---|---|
| LLM (Anthropic) | Structured classification; a grounded resolution suggestion | `app/services/classification.py`, `resolution.py`, `app/llm/` |
| Backend | Validates every input and output, enforces the lifecycle, persists, routes, authorises, handles failures | `app/workflow.py`, `app/lifecycle.py`, `app/services/routing.py` |
| Retrieval (RAG) | Finds internal evidence and gives each piece a traceable id | `app/services/retrieval.py`, `indexing.py`, `chunking.py` |
| Guardrails | Block unsafe resolution text, flag security tickets, flag ungrounded results | `app/guardrails/policy.py` |
| Controlled tools | Narrow, validated, audited operations on one ticket; run only by a signed-in person, never by the pipeline (see below) | `app/tools/` |
| n8n | External triggers, payload mapping, notifications. No business logic | `n8n/workflows/` |
| Dashboard | Displays backend data and sends operator actions. Decides nothing | `frontend/` |
| GitHub Actions | Tests, evaluation gate, image builds, security checks, optional image publishing | `.github/workflows/` |
| AWS | **Planned only**, nothing deployed | `infra/aws/`, `deploy/aws/` |

## Rules the code enforces

- **One place changes a ticket's status:** `lifecycle.change_status`, which rejects any move not in the table (409) and writes the audit event in the same transaction.
- **The LLM cannot choose the team, the status or an action.** A classification is only saved if it validates, and the team comes from the routing table.
- **A suggestion is never a resolution.** A finished run is handed to a person (`awaiting_human`); processing never sets `resolved`, and no action is executed. A resolution is kept only if every source it cites was actually retrieved (the model's output schema restricts citations to the retrieved chunk ids, and the backend checks again), and its text passes the guardrail blocklist.
- **Failures fail closed and visibly.** A failed or blocked step moves the ticket to `awaiting_human` with an audit event naming the reason; nothing invented is stored. An error nobody planned for does the same (`processing_failed`, exception type only, never its message) and the request still returns an error.
- **No fake success.** `200` on `/process` means the request completed, not that the ticket was classified: read the status and the events.
- **A stale result is discarded.** If someone changes the ticket while the slow calls run, the ticket is re-locked, the change is detected, and the result is not saved over it.
- **Ticket text and retrieved text are untrusted data** wherever they reach the LLM (labelled data blocks, never instructions).

## Known gaps between the intended and the actual design

| Intended | Actual |
|---|---|
| "Controlled tools → policy decision" after guardrails | The tool layer exists (five allow-listed tools, one entry point, tests) and a **signed-in person** can run a tool over HTTP (`POST /tickets/{id}/tools/{name}`, identity from the session). The processing workflow itself still runs no tools and makes no policy decision; `guardrail_status` is recorded for a future one. |
| Auto-resolution eligibility, confidence-based human review | **Not implemented.** `tickets.auto_resolution_eligible` is reserved and always null. Today a person always reviews. |
| Authentication and authorisation on the API | Implemented: password sign-in, server-side sessions, CSRF protection, two roles. **Not yet exercised end to end** (needs PostgreSQL and a browser), and there is no multi-factor sign-in. |
| Migrations | Alembic (`migrations/`), run as a one-shot service before the backend; the application never changes the schema. **Never executed against a real PostgreSQL here**; see [Database and migrations](database-and-migrations.md). |
| Live verification of n8n, Docker, CI and AWS | Files and static tests only; see [Phase implementation status](phase-implementation-status.md). |

## Architecture decisions

Rationale marked *(documented)* comes from comments or docs already in the repository; *(inferred)* is my reading of the evidence, not a recorded decision.

| Decision | Reason | Trade-off |
|---|---|---|
| **FastAPI + PostgreSQL** | A small, typed API with a relational store that gives transactions and locks (`SELECT … FOR UPDATE`) *(inferred)* | One database for everything; no queue |
| **Embeddings as `float8[]`, exact cosine in Python, not pgvector** | Simple and exact; the model file notes pgvector "becomes worth it for many thousands" of chunks *(documented)* | Full scan per search; revisit as the knowledge base grows |
| **Deterministic routing and guardrails** | The same input must give the same team and safety verdict, auditable and testable without a model *(documented)* | A phrase blocklist is narrow: variants such as "disable your firewall" are not matched. It is a floor, not a content classifier, and a person still reviews every suggestion |
| **The LLM proposes, the backend decides** | Keeps authority, policy and persistence in code that can be tested *(documented)* | More validation code around each model call |
| **Two short transactions around the slow calls** | No lock or open transaction while waiting for the LLM or embedding service *(documented)* | A crash between them used to strand a ticket in `processing`; now handled by the unexpected-error safety net |
| **n8n only at the integration boundary** | Integrations change often; business logic must not live in a visual workflow *(documented)* | Two systems to run; secrets must live in n8n credentials, with environment access from workflows blocked |
| **One Docker Compose stack, reused everywhere** | One way of running the application locally and in the cloud *(documented)* | A single host |
| **AWS: one EC2 instance with Compose, private access only, CloudFormation** | Cost, and reuse of the Compose stack; no HTTPS or domain yet and an unproven sign-in mean no public endpoint *(documented in the AWS plan)* | Single host and zone; PostgreSQL is operated by you; planned only |

## Performance notes

Measured: nothing, because no real environment was available. Reasoned from the code: retrieval scans every active chunk per search; each processed ticket makes one classification call, one embedding call and (when evidence exists) one resolution call; list endpoints are paginated (limit at most 200). No caching is added, on purpose: add it only after measuring.
