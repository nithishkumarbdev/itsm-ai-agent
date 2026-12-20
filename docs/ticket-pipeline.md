# Ticket lifecycle, classification and routing

## Ticket lifecycle

The allowed moves are defined in one table in `app/lifecycle.py`:

    new            -> processing
    processing     -> awaiting_human, resolved, escalated
    awaiting_human -> processing, resolved, escalated
    escalated      -> processing, closed
    resolved       -> closed
    closed         -> (nothing, terminal)

Every successful move writes a `status_changed` audit event in the same transaction as the
status update. Audit events are append-only: there are no endpoints to edit or delete them.

## Classification

`/process` moves the ticket to `processing`, then asks the LLM for a structured classification:
`category`, `priority`, `urgency`, `impact`, `confidence`, `reason`. The reply is validated
against a strict schema (`app/schemas/classification.py`); only a valid result is saved.
The LLM only proposes; the backend decides what is stored.

If the provider fails or its output is invalid, nothing is invented: a `classification_failed`
event is recorded and the ticket moves to `awaiting_human` (call `/process` again to retry).
A run that completes also ends in `awaiting_human`: the AI only suggests, a person reviews. A processed ticket is therefore never left in `processing`, which would look like a running job, and never `resolved`.
The response is still 200 with the ticket; check `status` and the ticket's events.

`confidence` is the model's own stated confidence. It is a signal, not a measured probability.

Configure the LLM in `.env` (`LLM_MODEL`, `LLM_API_KEY`, see `.env.example`). To check your
real configuration (calls the real API, not part of the tests):

    python -m scripts.check_llm

## Routing

The LLM understands the ticket; the backend decides where it goes. The LLM never chooses or
sets a team (if it returns one, it is ignored). After the classification is validated,
`app/services/routing.py` maps the category to a team with a fixed table:

| Category | Team |
|---|---|
| security | Security |
| vpn, network | Network |
| hardware | Hardware / IT Support |
| access, account | Access Management |
| email, software, other | IT Support |

Routing is a pure function of the category: same input, same team, no LLM, no database.
Nothing else (priority, confidence, ticket text) can change it, so security tickets always go to
Security. A missing or invalid category gets the fallback team (IT Support), never a guess.
If classification fails, no team is assigned at all.

Every routing decision is stored in a `routing_decided` audit event with the rule and reason
(`GET /tickets/{id}/events`), so "why did it go to Network?" is always answerable. Classification,
team and both audit events are saved in one transaction.

Not in Phase 4 on purpose: no priority overrides, and no confidence threshold or review flag.
Confidence is stored and audited so later policy can use it.
