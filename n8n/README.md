# n8n integration

n8n is the external integration layer. The FastAPI backend stays the only place that classifies,
routes, retrieves, generates, applies guardrails, authorizes actions, writes to the database and
audits.

```text
External event -> n8n webhook -> FastAPI /integrations/* -> existing ITSM pipeline
                                          |
                  Slack alert  <- n8n <---+  (result)
```

| n8n does | FastAPI does |
|---|---|
| receive events, check the payload shape, map field names | validate (again), create the ticket, decide everything about it |
| call the backend with the integration key | classification, routing, retrieval, resolution, guardrails |
| send Slack notifications, alert on failures | idempotency, lifecycle, audit |
| bounded retries of transient failures | processing exactly once |

## Workflows

| File | Purpose |
|---|---|
| `workflows/ticket-intake.json` | Webhook -> validate -> `POST /integrations/tickets` -> `POST /integrations/tickets/{id}/process` -> notify -> reply |
| `workflows/ticket-notifications.json` | Webhook -> pick a message from the ticket's guardrail status -> Slack |
| `workflows/error-handler.json` | Error Trigger -> Slack alert for any failed run |

## Running n8n

Any n8n instance works. The project's `compose.yaml` runs one with the right settings (see [Docker and local deployment](../docs/docker-and-local-deployment.md)). To try n8n alone instead:

```
npx n8n
```

**The workflows read no environment variables.** n8n runs with `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, so no expression or Code node can read the
process environment (which holds `N8N_ENCRYPTION_KEY`). Instead:

- **Secrets live in n8n credentials**, encrypted with `N8N_ENCRYPTION_KEY`: the backend integration key, the webhook key and the Slack bot token (next section).
- **The few non-secret addresses are written in the workflows**: the backend as `http://backend:8000` (the Compose service name), n8n's own notification webhook as
  `http://localhost:5678/webhook/itsm-notify`, and the dashboard link in messages as `http://localhost:3000`. If your setup differs (a different backend host, another dashboard port), edit those literals in the three
  workflows before importing, or in n8n afterwards. They are the only places.

## Credentials (create in n8n: Credentials -> New)

| Name (must match) | Type | Value |
|---|---|---|
| `ITSM Integration Key` | Header Auth, header `X-Integration-Key` | the backend's `INTEGRATION_API_KEY` |
| `ITSM Webhook Key` | Header Auth, header `X-Webhook-Key` | a different random secret; callers must send it to n8n's webhooks |
| `ITSM Slack Bot` | Slack API (access token) | a Slack bot token: create a Slack app with the `chat:write` scope, install it to the workspace, copy the Bot User OAuth Token, and invite the bot to the channel |

The exported workflows reference credentials by name and contain no ids or values. After importing, open each HTTP Request, Slack and Webhook node and select the credential.
The three Slack nodes post to the channel `itsm-alerts` by default: change the channel in each node to yours. The Slack node reports an error when Slack rejects a message (a wrong channel, a bot not in the channel),
so a rejected message is retried and then reported, never counted as sent.

Anyone who can edit a workflow can use these credentials from it, but cannot read their values, and cannot read the n8n environment.

## Importing

In n8n: Workflows -> Import from file, for each of the three files. They import inactive.
Then:

1. In `ITSM - Ticket Intake`, `ITSM - Ticket Notifications` and the error workflow, pick the credentials and set the Slack channel.
2. In the intake and notifications workflow settings, set **Error workflow** to `ITSM - Error Handler`.
3. Activate `ITSM - Ticket Notifications` first, then `ITSM - Ticket Intake`.

To update a workflow later, re-import the file over it; keep the JSON in Git as the source.

## Backend settings

```
INTEGRATION_API_KEY=<random secret>
```

Without it every `/integrations/*` request is refused with 503. Existing databases need two
changes (see [Database and migrations](../docs/database-and-migrations.md)).

## Payload contract

`POST {N8N}/webhook/itsm-intake`, header `X-Webhook-Key: <secret>`, JSON body:

```json
{
  "event_id": "web-form-000123",
  "source": "web_form",
  "requester": "employee@example.com",
  "title": "VPN keeps disconnecting",
  "description": "My VPN disconnects every few minutes."
}
```

| Field | Rule |
|---|---|
| `event_id` | required, up to 200 characters; the same event id from the same source is never ticketed twice |
| `source` | `web_form` or `web` (-> `web`), `email`, `slack` |
| `requester` | an email address |
| `title` | required, up to 200 characters |
| `description` | required, up to 5000 characters |

Any other field is dropped. Callers cannot set category, team, status, guardrail result or
anything else the backend decides.

Replies:

| HTTP | `status` | Meaning |
|---|---|---|
| 201 | `created` | ticket created and processed; includes `ticket_status`, `guardrail_status`, `notification` (`sent` or `failed`) |
| 200 | `duplicate_event` | this event was already received; the existing `ticket_id` is returned, nothing was reprocessed |
| 202 | `created_processing_failed` | the ticket exists but processing did not complete; an operator was alerted |
| 400 | `invalid_payload` | `errors` lists what is wrong; no ticket was created |
| 502 | `ticket_not_created` | the backend could not create the ticket (down, timed out, or rejected the key) |

A 201 means the ticket was processed, not that anything was fixed: `ticket_status` is `awaiting_human`
(a person reviews every processed ticket) and the suggestion is only a suggestion.

## Idempotency

Each event is keyed by `(source, event_id)`. The database enforces uniqueness, so two retries that
arrive at the same moment still create one ticket. A retry after a timeout returns the original
ticket with `duplicate: true`. Processing runs only for a `new` ticket, so a retried call never
reprocesses one, and never touches a ticket a person is handling. Duplicates are answered
immediately and send no second notification.

## Notifications

| Backend `guardrail_status` | Slack message |
|---|---|
| `passed` | ticket summary and the AI suggestion, labelled as a suggestion only |
| `requires_human_review` | "human review required"; no title and no suggestion text |
| `blocked_restricted_content` | "guardrails blocked a resolution"; no title |
| `ungrounded` | no suggestion was made |
| none (processing failed) | "could not finish processing" |

Messages never contain the requester, the description, prompts or credentials, and link to
`http://localhost:3000/tickets/{id}` (edit the address in the message nodes for another setup). A Slack outage does not affect the ticket: the intake reply
reports `notification: failed`. Email is not built.

## Retries and failures

HTTP Request nodes retry 2-3 times, 2 seconds apart, with 10-60 second timeouts. Retrying a
ticket creation is safe because of idempotency. n8n's retry setting retries any failed request,
including a 401 or 400; the payload is checked before calling the backend to keep those rare, and
a wrong integration key shows up as a 502 `ticket_not_created` after three quick attempts.
Failures that n8n handles itself (creation, processing, Slack) are answered or alerted in the
workflow; anything else triggers `ITSM - Error Handler`, which posts the workflow name, execution
id, failed node and the first 200 characters of the error to Slack (never ticket content).

## Testing

```
pytest tests/test_integrations.py tests/test_n8n_workflows.py
```

`test_n8n_workflows.py` checks the exported files (valid JSON, every node reachable, branches and
error outputs connected, no secrets or credential ids, only the two integration endpoints called,
bounded retries, security messages without titles, and that no workflow reads the environment). It does not run n8n.

With the backend and n8n running and the workflows active:

```
curl -s -X POST "$N8N_URL/webhook/itsm-intake" \
  -H "X-Webhook-Key: $WEBHOOK_KEY" -H "Content-Type: application/json" \
  -d '{"event_id":"demo-1","source":"web_form","requester":"employee@example.com","title":"VPN keeps disconnecting","description":"My VPN disconnects every few minutes."}'
```

Run it twice for the duplicate case; remove a required field for the 400 case; stop the backend
for the 502 case.

## Limitations

- The workflows have not been imported into a running n8n or run against live Slack, so node
  parameters may need adjusting for your n8n version. Only the workflow JavaScript has been executed.
- `INTEGRATION_API_KEY` is one shared key with no rotation or per-caller identity.
- The dashboard's own endpoints require a sign-in; n8n uses only the integration key, which opens nothing else.
- A retry after a timeout returns the first ticket even if the retried text differs.
- Email notification is not implemented.
