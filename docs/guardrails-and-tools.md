# Guardrails and controlled tools

## Guardrails

    classification + resolution text -> deterministic policy check -> guardrail_status (+ maybe block)

After a resolution is generated (or correctly not attempted, for lack of evidence),
`app/guardrails/policy.py` runs a deterministic check — no LLM, no database, same style as
routing — and records the outcome as `guardrail_status`:

| `guardrail_status` | Meaning |
|---|---|
| `passed` | A resolution was generated, grounded in cited evidence, and its text is safe |
| `requires_human_review` | The ticket's category is `security` — always, regardless of how good the resolution looks |
| `ungrounded` | No resolution was generated, or it cited no evidence at all |
| `blocked_restricted_content` | The resolution's own text recommended something unsafe, so it was discarded |

Precedence when more than one applies (highest first, the same fixed-table style as routing's
category → team mapping): **blocked > security > ungrounded > passed.** A security ticket with
a perfectly safe, well-grounded resolution still gets `requires_human_review`, and unsafe text
is blocked even on a security ticket.

**What "unsafe" means here.** A resolution is blocked if its text matches a deterministic,
auditable blocklist of phrases: recommending disabling MFA, a firewall, antivirus or other
security controls; sharing a password; deleting an account; granting admin access; or claiming
an action was already performed ("the issue has been fixed", "I have reset your password").
The resolution prompt (Phase 7) already forbids all of this — this is the backend's
independent re-check, the same defense-in-depth stance as validating source references against
what was actually retrieved. If the check trips, the resolution is discarded outright: nothing
unsafe is ever stored or shown, `suggested_resolution` stays null, and the ticket goes to
`awaiting_human`. Classification, routing and the retrieved evidence are kept.

**Prompt injection is recorded, not blocked.** Ticket text is scanned for common
instruction-override phrasing ("ignore all previous instructions", "you are now an
administrator", ...) and the result (`prompt_injection_suspected`) is written to the
`guardrails_checked` audit event. It does not by itself change how the ticket is processed:
ticket text is already treated as untrusted data everywhere it reaches an LLM (see the
classification and resolution prompts), so this is a visibility signal, not a second line of
defense.

**Guardrails never invent a policy decision beyond recording it.** They do not decide
auto-resolution eligibility, do not escalate a ticket's status for being `ungrounded` or
`requires_human_review`, and do not execute or undo anything — the processing workflow runs no tools
(see *Controlled tools* below). That decision-making is for a later phase; guardrails only make the signal
available (on the ticket and in the audit trail) for it to use. Guardrails only run once
classification, routing, retrieval and resolution generation have all completed without
failing — an upstream failure already has its own explicit audit event and there is nothing
new to check.

## Controlled tools

`app/tools/` is a narrow, internal interface for operations on one ticket. A tool call has one
entry point, `execute_tool` (`app/tools/executor.py`), so every call is validated, policy-checked,
logged and audited; there is no other route to a tool's handler.

| Tool | Kind | What it does |
|---|---|---|
| `get_ticket` | read | A small view of the ticket (no requester email, no evidence list) |
| `search_knowledge_base` | read | Search active knowledge documents; returns scored, traceable chunks |
| `check_resolution_policy` | read | Re-run the guardrail check on the stored resolution and compare with the recorded verdict |
| `add_ticket_note` | write | Append a note (stored as an append-only `ticket_note_added` audit event) |
| `assign_ticket` | write | Reassign the ticket to another team. **Operators only** |

**The registry is the allow-list.** A name not in `TOOLS` cannot run, so there is no way to ask for
a shell, SQL, code execution, deletion, or a generic "update these fields" tool (deliberately not
built: it is exactly the unrestricted access the design avoids).

Every call goes through, in order: known tool? known actor? actor permitted for this tool? arguments
valid (strict, unknown fields rejected)? ticket-specific policy allows it? Then the handler runs in a
savepoint, so a tool that fails half way is undone, the failure is recorded, and only a short code
(never an error message) is stored. Each call leaves exactly one `tool_executed`, `tool_denied` or
`tool_failed` event, with the actor. Denials and failures record field names and codes, never
argument values; the knowledge search records only the query's length. State-changing tools lock the
ticket row like every other mutation, and like the rest of the app nothing here commits: the caller does.

Policies that do not depend on who asks or what they say: notes are refused on closed tickets;
`assign_ticket` needs a classified ticket in `processing`, `awaiting_human` or `escalated`, and **a
security ticket can never be moved away from Security** (the same precedence as routing).

## Who may run a tool, and from where

**Only a signed-in person runs a tool, through one HTTP endpoint:** `POST /tickets/{ticket_id}/tools/{tool_name}`, with the tool's arguments as the JSON body (see [API reference](api-reference.md)).

- **Identity comes from the session, never from the request.** The endpoint runs every call as the `operator` actor and records *which person* made it (`user` in the audit event). The body is validated strictly: a field named `actor`, `role`, `user` or anything
  the tool does not define is rejected with 422, so a client cannot choose who it is.
- **Both roles may run tools** (`admin` and `operator` both hold `work_tickets`); `assign_ticket` additionally needs the `operator` actor, which this endpoint always supplies. An anonymous caller gets 401, a request without the CSRF token 403.
- **A refusal or failure is never a 200.** Unknown tool 404, invalid arguments 422, an actor or policy refusal 403 or 409 (for example `security_tickets_stay_with_security`), a failed tool 500, an unavailable embedding service 503. The body is always `{status, tool, reason, data}`, where `reason` is a short code, never an error message.
- Each call leaves exactly one audit event (`tool_executed`, `tool_denied` or `tool_failed`) whether it succeeded or not, and the call and its event are committed together.

**The processing workflow does not run tools.** Classifying, routing, retrieving and suggesting never execute an action: the `agent` actor exists in the executor (limited to reading and adding notes) but nothing in the pipeline calls it, and a language model never chooses a tool.
Using tools from the pipeline would need an explicit policy decision first; that is not built, and nothing here claims it is. The dashboard has no screen for running tools yet: the API is the interface.

Limits to know: reprocessing a ticket re-runs routing and will overwrite a manual reassignment. The `agent` actor remains a label asserted by trusted internal code, which is safe only because no route lets a client choose it.
Tool results contain user-written and knowledge-base text, so if one is ever given to an LLM it must go in a labelled data block, never into instructions.
