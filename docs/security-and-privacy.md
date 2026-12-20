# Security and privacy

This is a practical review of what the project does and does not protect. It is not a penetration test or a certification.

## Authentication and authorisation

**Every endpoint needs a signed-in user**, except `GET /health`, `POST /auth/login`, and `/integrations/*` (its own key). There is no default account: administrators create users on the command line (`python -m scripts.manage_users`), and there is no HTTP route that can create one.

- **Passwords** are hashed with scrypt (a memory-hard function from the standard library; per-user salt; parameters stored with the hash so they can be raised later), at least 12 characters, compared in constant time. A login for an unknown, inactive or locked user does the same work and gives the same answer as a wrong password, so it reveals nothing. Five wrong passwords lock the account for 15 minutes.
- **Sessions** are server-side. The cookie holds a random token (HTTP-only, SameSite=Lax, `Secure` over HTTPS); the database stores only its SHA-256, so a copy of the database holds no usable session. They last 8 hours by default, and logout, a password change or deactivating the user ends them at once. Nothing is kept in `localStorage`.
- **CSRF.** Every state-changing request needs the session's CSRF token in `X-CSRF-Token`, enforced in the one dependency every protected route builds on, so a route cannot forget it. CORS allows one origin (the dashboard's), with credentials.
- **Roles.** `operator`: work tickets, read the knowledge base. `admin`: also change the knowledge base. Roles come from the database and the session, never from the request. Unknown roles are denied everything.
- **Tools** run as the signed-in person (see [Guardrails and tools](guardrails-and-tools.md)); a client cannot name an actor.

What this does **not** give you: multi-factor sign-in, single sign-on, a user-management screen, rate limiting beyond the account lock, or session listing and revocation by an administrator. **This authentication code has been checked only by static analysis and by tests that need a database and a browser
to run: it has not yet run end to end.** Treat the first real deployment as a review, and keep the stack off the public internet (the planned AWS design has no public endpoint) until it has.

## Trust boundaries

| Data | Treated as | Where it matters |
|---|---|---|
| Ticket title and description | Untrusted | Sent to the LLM only inside a labelled data block; prompt-injection phrasing is detected and recorded, never obeyed |
| Retrieved knowledge text | Untrusted | Same: a labelled evidence block, never instructions |
| LLM output | A proposal | Classification must validate against fixed enums; citations must be chunk ids that were actually retrieved; resolution text must pass the guardrail blocklist |
| Tool arguments and tool names | Untrusted | Strict argument models reject unknown fields; only the five allow-listed tools exist; values are never written to the audit trail |
| n8n payloads | Untrusted | Validated in n8n and again by the backend |

## What is in place

- **Secrets.** Settings marked secret are masked (`SecretStr`), so they do not appear in logs or error messages. `.env` is git-ignored and docker-ignored; images contain no secrets; n8n stores credentials encrypted with `N8N_ENCRYPTION_KEY`; exported workflows contain none (checked in CI). `scripts/scan_secrets.py` fails CI on a recognisable committed secret, and `pip-audit`/`npm audit` run in CI.
- **API.** Request validation on every body and query; one allowed CORS origin; every database or unexpected error returns a generic message (details only in the log). The integration key is compared in constant time and the endpoints are disabled, not open, when it is unset. There is no general rate limiting (only the account lock on sign-in).
- **Failure behaviour.** Anything that fails or is blocked leaves the ticket with a person (`awaiting_human`), never "resolved". The audit records error codes and exception types, never exception messages, which can echo ticket text or provider output.
- **Tools.** One entry point; unknown tool, unknown actor and actor-not-permitted are denied and audited; `assign_ticket` is operator-only; an automated `agent` may only read and add notes. Over HTTP the actor is always taken from the session (a client cannot choose it) and the audit names the person. The processing workflow runs no tools.
- **Containers.** Backend and dashboard run as non-root with all Linux capabilities dropped and `no-new-privileges`; every published port is bound to `127.0.0.1`; PostgreSQL is not published. Not done: read-only root filesystems, and capability dropping for PostgreSQL and n8n (the images need them).
- **n8n.** `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`: workflow expressions and Code nodes cannot read the container's environment, which holds the encryption key. The workflows read no environment variable, secrets (Slack bot token, integration key, webhook key) are n8n credentials, and n8n is given neither the database password nor an AI key. An editor can still *use* a credential from a workflow, so restrict editor access.
- **GitHub Actions.** Default token is read-only; `pull_request_target` is not used; forks get no secrets (none are needed); AWS access is by OIDC with no stored key, restricted to one repository and one environment; only first-party actions plus one SHA-pinned AWS action are used.

## Privacy: what leaves your system

Ticket titles and descriptions, and the knowledge text selected as evidence, are **sent to the configured AI providers** (Anthropic for classification and resolution, an OpenAI-compatible service for embeddings).
Do not put data into tickets or the knowledge base that you are not allowed to send to those providers. Audit events contain ticket ids, categories, scores and error codes, not ticket text; log lines are similar but a failure line can include the provider's error details.
The database holds ticket text in plain columns.

## Limits of this review

- **Git history was not inspected** (the audited copy has no `.git`). Before publishing, scan the full history for secrets (for example with gitleaks or trufflehog). If a real credential was ever committed it must be **rotated**: deleting it from the current files does not revoke it, and removing it from history does not undo past exposure.
- The guardrail blocklist is a short list of phrases: it catches "disable the firewall" but not every rewording. It is a floor; a person reviews every suggestion.
- The dependency audits run in CI; they were not run in the audit environment (no network). A clean audit does not prove a dependency is safe.
- No penetration test, load test or threat-modelling workshop was performed.

## Reporting a vulnerability

See [`SECURITY.md`](../SECURITY.md).
