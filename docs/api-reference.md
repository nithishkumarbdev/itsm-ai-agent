# API reference

The authoritative, always-current reference is the generated OpenAPI documentation: start the backend and open
`http://localhost:8000/docs` (interactive) or `/openapi.json`. This page is the overview, and `tests/test_docs.py` fails if a route
is added without being listed here.

## Authentication

Every endpoint needs a **signed-in user**, except `GET /health`, `POST /auth/login`, and `/integrations/*`, which has its own key.

- **Sign in** with `POST /auth/login` (`{"username": ..., "password": ...}`). The response sets an **HTTP-only, SameSite=Lax session cookie** (add `Secure` with `SESSION_COOKIE_SECURE=true` over HTTPS) and returns a **CSRF token**.
- **Every state-changing request** (`POST`, `PUT`, `PATCH`, `DELETE`) must send that token in the `X-CSRF-Token` header, or it is refused with 403. Reads need only the cookie. `GET /auth/me` returns the token again after a page reload.
- **Roles.** `operator`: everything about tickets, plus reading the knowledge base. `admin`: that, plus creating, changing and indexing knowledge-base documents. A request the role does not allow gets 403.
- Sessions last `SESSION_TTL_HOURS` (default 8). Logging out, changing a password or deactivating a user ends the sessions at once. Five wrong passwords lock an account for 15 minutes.
- **Users are created with the command line**, not over HTTP: `python -m scripts.manage_users`. There is no default account.
- **`/integrations/*`** uses the separate `X-Integration-Key` header (compared in constant time; not configured means 503, never open). That key does **not** open any other endpoint, and a user session does not open `/integrations/*`.
- Browsers: only the dashboard's own origin (`FRONTEND_ORIGIN`) may call the API with credentials.

See [Security and privacy](security-and-privacy.md).

## Endpoints

| Endpoint | Who may call it | Response model | Success | What it does |
|---|---|---|---|---|
| `POST /auth/login` | public | `SessionRead` | 200 | Sign in. Sets the HTTP-only session cookie and returns the CSRF token for later requests; every failure answers the same 401. |
| `POST /auth/logout` | signed in | `(plain JSON)` | 204 | End this session at once, even if the cookie was copied. Needs the CSRF token. |
| `GET /auth/me` | signed in | `SessionRead` | 200 | Who is signed in, plus the CSRF token (the dashboard calls this when it loads). |
| `GET /evaluation/latest` | signed in | `EvaluationReport` | 200 | The metrics and per-case results from the last `python -m scripts.run_evaluation` run. |
| `GET /health` | public | `(plain JSON)` | 200 | Application and database health: 503 when the database cannot be reached. Says nothing about the AI providers. |
| `POST /integrations/tickets` | `X-Integration-Key` | `IntegrationIntakeResponse` | 201 | Create a ticket from an external event, at most once per (source, event_id). |
| `POST /integrations/tickets/{ticket_id}/process` | `X-Integration-Key` | `IntegrationProcessResponse` | 200 | Process a ticket once: only a `new` ticket is processed; for any other status nothing runs and `processed` is `false`. |
| `GET /knowledge` | signed in | `list[KnowledgeDocumentSummary]` | 200 | List documents (without their content), ordered by title. |
| `POST /knowledge` | signed in, **admin** | `KnowledgeDocumentRead` | 201 | Add a document to the knowledge base. |
| `GET /knowledge/chunks/{chunk_id}` | signed in | `KnowledgeChunkRead` | 200 | One chunk's full text, by id. |
| `POST /knowledge/search` | signed in | `KnowledgeSearchResponse` | 200 | Find the knowledge chunks most relevant to a text, with similarity scores and sources. |
| `GET /knowledge/{document_id}` | signed in | `KnowledgeDocumentRead` | 200 | One document with its full content. |
| `PATCH /knowledge/{document_id}` | signed in, **admin** | `KnowledgeDocumentRead` | 200 | Change a document, or activate or deactivate it. |
| `POST /knowledge/{document_id}/index` | signed in, **admin** | `IndexResultRead` | 200 | Chunk and embed one document so it can be retrieved. |
| `GET /tickets` | signed in | `TicketListResponse` | 200 | List tickets with filters, sorting and pagination (see below). |
| `POST /tickets` | signed in (admin or operator) | `TicketRead` | 201 | Create a ticket (also records `ticket_created`). |
| `GET /tickets/stats` | signed in | `TicketStats` | 200 | Counts for the dashboard overview, computed by the database. |
| `GET /tickets/{ticket_id}` | signed in | `TicketRead` | 200 | One ticket; 404 if unknown. |
| `GET /tickets/{ticket_id}/events` | signed in | `list[AuditEventRead]` | 200 | The ticket's history, oldest first. |
| `POST /tickets/{ticket_id}/process` | signed in (admin or operator) | `TicketRead` | 200 | Run the pipeline: classification, routing, retrieval, resolution suggestion, guardrails. A `200` does not mean it was resolved (see Errors). |
| `POST /tickets/{ticket_id}/status` | signed in (admin or operator) | `TicketRead` | 200 | Move a ticket to another status, only if the lifecycle allows it (see app/lifecycle.py). |
| `POST /tickets/{ticket_id}/tools/{tool_name}` | signed in (admin or operator) | `ToolResult` | 200 | Run ONE allow-listed tool as the signed-in person. The body is the tool's arguments; the actor comes from the session. One audit event per call (see [Guardrails and tools](guardrails-and-tools.md)). |

## Listing tickets

`GET /tickets` returns `{items, total, limit, offset}`. Query parameters (all optional): `limit` (1 to 200, default 50), `offset` (default 0),
`status`, `priority` (`P1` to `P4`), `category`, `assigned_team`, `guardrail_status`, `q` (case-insensitive substring of the title, at most 200 characters),
`sort_by` (default `created_at`) and `sort_dir` (`asc` or `desc`, default `desc`).

## Creating a ticket

`POST /tickets` body: `source` (`web`, `email`, `slack`, `other`), `requester` (a valid email address), `title`, `description`.
`POST /integrations/tickets` takes the same fields plus `event_id`; a repeated `(source, event_id)` returns the existing ticket with `duplicate: true` and status 200.

## Ticket statuses

`new`, `processing`, `awaiting_human`, `resolved`, `escalated`, `closed`. Moves are limited to the table in [Ticket pipeline](ticket-pipeline.md);
anything else returns 409.

## Errors

| Status | Meaning |
|---|---|
| 401 | No valid session (or, for `/integrations/*`, a wrong or missing key). Login failures are always the same message |
| 403 | The role may not do this, or the CSRF token is missing or wrong |
| 503 | `/integrations/*` only: the key is not configured |
| 404 | Unknown ticket, document or chunk |
| 409 | Illegal status transition, or a duplicate knowledge-document title |
| 422 | The request body or query parameters failed validation |
| 503 | The database or the embedding service is unavailable, or the knowledge index does not match the configured embedding model |
| 500 | Any other internal error. The body is always a generic message: details go to the log, never to the client |

A `200` from `POST /tickets/{id}/process` does **not** mean the ticket was resolved or even classified. **Every run ends in `awaiting_human`**, completed or not: a person reviews it.
Tell a completed run from a failed one by the filled fields, `guardrail_status`, and the audit events (`GET /tickets/{id}/events`: `classification_failed`, `retrieval_failed`, `resolution_failed`, `guardrails_checked`). An unexpected error returns 5xx, and the ticket is also moved to
`awaiting_human` with a `processing_failed` event.
