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

Any n8n instance works. The project's `compose.yaml` runs one with the right settings (see the main README, "Docker & Local Setup"). To try n8n alone instead:

```
npx n8n
```

n8n reads these environment variables (set them before starting it; none belong in the workflow files):

```
FASTAPI_BASE_URL=http://localhost:8000
N8N_NOTIFY_WEBHOOK_URL=http://localhost:5678/webhook/itsm-notify
SLACK_WEBHOOK_URL=<your Slack incoming webhook URL>
DASHBOARD_BASE_URL=http://localhost:5173
N8N_BLOCK_ENV_ACCESS_IN_NODE=false
```

`N8N_BLOCK_ENV_ACCESS_IN_NODE=false` lets the workflows read the variables above. It also lets
anyone who can edit workflows read every environment variable of that n8n process, so only run it
that way on an instance whose editors you trust, and keep unrelated secrets out of its environment.

## Credentials (create in n8n: Credentials -> New -> Header Auth)

| Name (must match) | Header name | Value |
|---|---|---|
| `ITSM Integration Key` | `X-Integration-Key` | the backend's `INTEGRATION_API_KEY` |
| `ITSM Webhook Key` | `X-Webhook-Key` | a different random secret; callers must send it to n8n's webhooks |

The exported workflows reference credentials by name and contain no ids or values. After
importing, open each HTTP Request and Webhook node and select the credential.

## Importing

In n8n: Workflows -> Import from file, for each of the three files. They import inactive.
Then:

1. In `ITSM - Ticket Intake`, `ITSM - Ticket Notifications` and the error workflow, pick the credentials.
2. In the intake and notifications workflow settings, set **Error workflow** to `ITSM - Error Handler`.
3. Activate `ITSM - Ticket Notifications` first, then `ITSM - Ticket Intake`.

To update a workflow later, re-import the file over it; keep the JSON in Git as the source.

## Backend settings

```
INTEGRATION_API_KEY=<random secret>
```

Without it every `/integrations/*` request is refused with 503. Existing databases need two
changes (see the main README, "Upgrading an existing database").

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

A 201 means the ticket was processed, not that anything was fixed: `ticket_status` is usually
`processing` and the suggestion is only a suggestion.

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
`DASHBOARD_BASE_URL/tickets/{id}`. A Slack outage does not affect the ticket: the intake reply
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
bounded retries, security messages without titles). It does not run n8n.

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
- The dashboard's own endpoints still have no authentication.
- A retry after a timeout returns the first ticket even if the retried text differs.
- Email notification is not implemented.
