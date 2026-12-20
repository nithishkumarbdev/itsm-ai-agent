# Operations and troubleshooting

## Reading the system's state

- **`GET /health`** runs `SELECT 1`: `200` means the process and the database are fine, `503` means the database cannot be reached. It says nothing about the AI providers: a provider outage never makes the application unhealthy, it makes tickets land in `awaiting_human`.
- **A ticket's story** is `GET /tickets/{id}/events` (the dashboard's audit timeline). Event types: `ticket_created`, `status_changed`, `processing_started`, `classification_completed` / `classification_failed`, `routing_decided` / `routing_failed`, `knowledge_retrieved` / `retrieval_failed`, `resolution_generated` / `resolution_failed`, `guardrails_checked`, `processing_failed`, and the tool events `tool_executed`, `tool_denied`, `tool_failed`, `ticket_note_added`.
- **Logs.** The application logs one line per step with ticket id, category, team, scores and latency. Ticket text is not logged, but a failure line can include the provider's error details. Only warnings and errors from application code, plus uvicorn's access log, are shown by default (the application does not configure log levels). In Docker: `docker compose logs -f backend`.

## Common situations

| Symptom | Cause and action |
|---|---|
| A processed ticket is in `awaiting_human` | That is the normal end of **every** run (a person reviews it), successful or not. To see whether it succeeded, read its events and `guardrail_status`: `classification_failed`, `retrieval_failed`, `resolution_failed` or a guardrail block say what went wrong. After fixing the cause (a missing key, a provider outage), `POST /tickets/{id}/process` again: `awaiting_human → processing` is allowed. |
| A ticket sits in `processing` | Only possible if an unexpected error happened **and** the database was also unreachable while the backend tried to hand the ticket over (the log says "could not hand ticket ... after an unexpected error"). Move it by hand: `POST /tickets/{id}/status` with `{"status":"awaiting_human"}`, then process it again. |
| `POST /tickets/{id}/process` returns 409 | The ticket is not in a status that can start processing (`processing`, `resolved`, `closed`). Closed tickets are terminal. |
| Every ticket goes to `awaiting_human` with `classification_failed` | `LLM_MODEL` or `LLM_API_KEY` is unset, or the provider is failing. The event's `error_type` says which. |
| `retrieval_failed` / `index_incompatible` | The embedding key or model is unset, or the knowledge index was built with a different embedding model or dimension. Run `python -m scripts.index_knowledge` to re-embed (it re-embeds when the model changed). |
| Retrieval returns nothing | The knowledge base is empty or not indexed (`seed_knowledge`, then `index_knowledge`), or `RETRIEVAL_MIN_SCORE` is too high for your embedding model. The ticket then gets no resolution and the guardrail status `ungrounded`: that is correct behaviour, not an error. |
| `/integrations/*` returns 503 | `INTEGRATION_API_KEY` is not set on the backend. 401: n8n's credential does not match it. |
| Dashboard says it cannot reach the backend | Open it at exactly the allowed origin (`FRONTEND_ORIGIN`, `http://localhost:3000` in Docker): CORS allows one origin. After changing `BACKEND_PORT`, rebuild the dashboard: the API address is compiled in. |
| Docker: `required variable POSTGRES_PASSWORD is missing` | Set it in `.env` ([Configuration](configuration.md)). |
| Docker: a service stays `unhealthy` | `docker compose logs <service>`. |
| `column ... does not exist` | The database predates a model change: run the upgrade script in [Database and migrations](database-and-migrations.md). |
| Evaluation report page is empty | No run yet: `python -m scripts.run_evaluation` (it creates throwaway tickets in the configured database). |

## Signing in and users

| Symptom | Cause and action |
|---|---|
| Every request answers 401 after signing in | The browser is not sending the session cookie. Over plain HTTP `SESSION_COOKIE_SECURE` must be `false`; the dashboard and API must both be opened as `localhost`; `FRONTEND_ORIGIN` must equal the dashboard's exact address (CORS allows one origin). |
| "Invalid username or password" with the right password | The account may be **locked** (five wrong attempts lock it for 15 minutes; the message is deliberately the same), inactive, or the username differs (usernames are case-insensitive and lower-cased). Reset with `python -m scripts.manage_users set-password --username NAME`, which also ends all of that user's sessions and clears the lock. |
| 403 on a request that worked in the browser before | The CSRF token is missing or stale (sign in again), or the role may not do it (changing the knowledge base is admin-only). |
| "Your session has ended" | The session expired (`SESSION_TTL_HOURS`, default 8), was ended by a logout elsewhere, or the user was deactivated or had the password changed. |
| Nobody can sign in and no user exists | Create one: `python -m scripts.manage_users create --username NAME --role admin` (in Docker: `docker compose run --rm backend python -m scripts.manage_users create ...`). There is no default account and no way to create one over HTTP. |
| Lost the only administrator's password | `python -m scripts.manage_users set-password --username NAME` on the server; it needs database access, as it should. |

## Migrations

| Symptom | Cause and action |
|---|---|
| The stack starts but the backend never does; `docker compose logs migrate` shows an error | The migration failed and the backend deliberately waits for it. A message "no NOT NULL column ..." means an existing database has drifted: back it up and read [Database and migrations](database-and-migrations.md). A failed migration changes nothing (it is one transaction). |
| Backend log: "database schema is at revision ... but the application expects ..." | Run `alembic upgrade head`. |
| A script says "has `alembic upgrade head` been run?" | The scripts refuse to create tables themselves; migrate first. |

## Safe and unsafe operations

- Stopping, restarting and rebuilding keep the data. `docker compose down -v` deletes the database and n8n volumes: not a routine cleanup.
- Take a backup before any upgrade ([Database and migrations](database-and-migrations.md)).
- Do not run the evaluation against a database whose tickets matter.
