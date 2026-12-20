# n8n integrations

n8n is the **integration boundary**: it receives external events, checks and maps them, calls the backend, and sends notifications. It decides nothing about
tickets. Classification, routing, retrieval, resolution, guardrails and any action stay in FastAPI. The workflows, the payload contract, the credentials and
the setup steps are in [`n8n/README.md`](../n8n/README.md); this page is the overview.

## What the backend offers n8n

Two endpoints, both protected by the `X-Integration-Key` header (`INTEGRATION_API_KEY`; not configured means 503, never open):

| Endpoint | Behaviour |
|---|---|
| `POST /integrations/tickets` | Creates a ticket **at most once per `(source, event_id)`**. A repeat (a retry after a timeout, say) returns the existing ticket with `duplicate: true` and status 200. A retry racing the original is resolved by a database unique constraint, not by a check-then-insert. |
| `POST /integrations/tickets/{id}/process` | Runs the normal processing **only for a `new` ticket**. For any other status nothing runs and `processed` is `false`, so an automated retry can never reprocess a ticket or fight a person handling it. Retrying a failed ticket is an operator action in the dashboard. |

If processing hits an unexpected error the backend returns 5xx and moves the ticket to `awaiting_human` (event `processing_failed`); a retry from n8n then correctly does nothing.

## The three workflows

Exported in `n8n/workflows/`: `ITSM - Ticket Intake`, `ITSM - Ticket Notifications` and `ITSM - Error Handler`.

**Secrets never pass through the environment.** n8n runs with `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, so workflow expressions and Code nodes cannot read the container's environment (which holds
`N8N_ENCRYPTION_KEY`), and the workflows read no environment variable (`tests/test_n8n_workflows.py` fails if one appears). Credentials live in n8n, encrypted with the encryption key: two Header Auth
entries (the backend integration key and the webhook key) and a Slack bot token used by the Slack nodes. Exported workflows contain no credential values or ids. The non-secret addresses
(`http://backend:8000`, n8n's own notify webhook, the dashboard link) are literals in the workflows. Slack alerts for review and blocked tickets leave out the title and the suggested resolution.

Inside Docker Compose n8n reaches the backend at `http://backend:8000`, never `localhost`. Anyone who can edit a workflow can *use* the credentials from it, so give editor access only to people you trust.

## The n8n version, and how to upgrade it safely

Compose pins `N8N_IMAGE_TAG` to **1.78.1**, which is old (early 2025). **Do not expose this n8n beyond localhost** until it has been upgraded and you have read n8n's security advisories for the version you run. The pin is deliberately **not changed here**, because an upgrade can only be
proven with a running n8n, and that has not been possible: no n8n was available when this was written. Nothing below has been executed.

What n8n's official 2.0 breaking-changes page says that matters for *these* workflows (re-read the page for the exact target version before upgrading; it is the authority):

| Change in 2.0 | Our workflows |
|---|---|
| Environment variables are blocked from nodes by default | Already the design here: `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, and the workflows read none. |
| Code nodes run in isolated task runners; some JavaScript features are removed | One Code node (*Validate and Normalize Payload*) uses plain JavaScript on `$input`; it uses no environment, `require` or `$evaluateExpression` (a test enforces that). Run it once in the target version to confirm. |
| Nodes that run commands or touch files are disabled by default | None are used (a test enforces that). |
| Settings-file permissions are enforced | The data directory `/data/n8n` is owned by uid 1000 (the `node` user) on AWS and is a named volume locally; check `docker compose logs n8n` after the upgrade. |
| Webhook, OAuth and sub-workflow behaviour changes | Webhooks use header authentication and answer through *Respond to Webhook*; there are no sub-workflows and no OAuth (Slack uses a bot token credential). Verify each webhook in the new version. |

The safe order, in an isolated copy, never on the only copy of the data:

1. **Back up** the `n8n_data` volume (and keep `N8N_ENCRYPTION_KEY`: without the same key saved credentials cannot be decrypted).
2. Start the **target version** against a *copy* of that volume (for example a second Compose project with its own volume restored from the backup), with the same `N8N_ENCRYPTION_KEY`. If n8n documents a stepped path from 1.x to the target, follow every step; do not skip one.
3. Check: it starts, the three workflows and their credentials load (credential decryption works), the intake webhook accepts a test event and the ticket appears exactly once (send it twice: the second is a duplicate), the notification webhook posts to a test Slack channel, and the error workflow fires when you break a credential.
4. Only then change `N8N_IMAGE_TAG` (in `.env`; the default in `compose.yaml` and the AWS stack parameter follow) and apply it to the real stack, keeping the old volume until the new version has run for a while.

## What is verified, and what is not

| Aspect | State |
|---|---|
| Export validity (JSON, connected nodes, no credentials or secrets, no hard-coded backend URL) | Automated: `tests/test_n8n_workflows.py` (20 tests), run in CI |
| Backend side of the contract (auth, idempotency, process-once) | Covered by `tests/test_integrations.py` (needs PostgreSQL) |
| **Execution of the workflows in a live n8n** | **Never done.** The workflows have never been imported into a running n8n, and the pinned n8n version has not been upgraded or tested |
| **Slack delivery** | **Never tested.** Email notification is not built |
| Inbound webhooks from outside | Not possible in the planned AWS deployment (the instance has no public endpoint) |
