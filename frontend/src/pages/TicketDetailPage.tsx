import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/endpoints";
import { messageFor } from "../api/errors";
import { CategoryText, Empty, ErrorState, Field, GuardrailDetail, Loading, PriorityBadge, Section, StatusBadge } from "../components";
import { eventLabel, formatScore, formatTime, formatTimestamp, guardrailLabel, shortId } from "../display";
import { useAsync } from "../hooks";
import type { AuditEvent, KnowledgeChunk, RetrievedDocumentRef, Ticket, TicketStatus } from "../types/api";

const TOOL_EVENTS = new Set(["tool_executed", "tool_denied", "tool_failed", "ticket_note_added"]);

/** One retrieved source. The ticket stores only references, so the chunk text is fetched on
 * demand from the backend; if the document was re-indexed since, that is a 404 and we say so. */
function SourceRow({ source }: { source: RetrievedDocumentRef }) {
  const [open, setOpen] = useState(false);
  const [chunk, setChunk] = useState<KnowledgeChunk | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && !chunk && !loading) {
      setLoading(true);
      setError(null);
      try { setChunk(await api.getKnowledgeChunk(source.chunk_id)); } catch (e) { setError(e); }
      setLoading(false);
    }
  }

  return (
    <li>
      <strong>{source.document_title}</strong> <span className="muted">(category {source.category}, version {source.version}, score {formatScore(source.similarity_score)})</span>
      <div><button aria-expanded={open} onClick={toggle}>{open ? "Hide section" : "Show section"}</button></div>
      {open && loading ? <Loading label="Loading section..." /> : null}
      {open && error ? <p className="muted">This section is no longer available (the document may have been updated since). {messageFor(error)}</p> : null}
      {open && chunk ? <div><p className="note">{chunk.section}</p><div className="ticket-text">{chunk.content}</div></div> : null}
    </li>
  );
}

function ActionControls({ ticket, onDone }: { ticket: Ticket; onDone: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  async function run(label: string, action: () => Promise<Ticket>) {
    setBusy(label);
    setMessage(null);
    try {
      const updated = await action();
      // Report what the backend actually returned, never a blanket "success".
      setMessage({ kind: "ok", text: `${label}: ticket is now ${updated.status.replace("_", " ")}; guardrails ${guardrailLabel(updated.guardrail_status)}.` });
    } catch (e) {
      setMessage({ kind: "error", text: `${label} failed: ${messageFor(e)}` });
    }
    setBusy(null);
    onDone(); // always refetch ticket + audit trail, even after a failure
  }

  const move = (status: TicketStatus, label: string) => (
    <button disabled={busy !== null} onClick={() => run(label, () => api.changeTicketStatus(ticket.id, status))}>
      {busy === label ? `${label}...` : label}
    </button>
  );

  return (
    <div>
      <div className="actions">
        <button disabled={busy !== null} onClick={() => run("Process ticket", () => api.processTicket(ticket.id))}>
          {busy === "Process ticket" ? "Processing..." : "Process ticket"}
        </button>
        {move("escalated", "Escalate")}
        {move("resolved", "Mark resolved")}
        {move("closed", "Close")}
      </div>
      <p className="note">Every action is validated by the backend; a move the lifecycle does not allow is refused with its reason.</p>
      {message ? <p role={message.kind === "error" ? "alert" : "status"} className={message.kind === "error" ? "error" : ""}>{message.text}</p> : null}
    </div>
  );
}

function EventItem({ event }: { event: AuditEvent }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <span className="muted">{formatTime(event.created_at)}</span> <strong>{eventLabel(event.event_type)}</strong> - {event.message}
      {event.details ? <> <button aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide details" : "Details"}</button></> : null}
      {open && event.details ? <pre>{JSON.stringify(event.details, null, 2)}</pre> : null}
    </li>
  );
}

export function TicketDetailPage() {
  const { ticketId = "" } = useParams();
  const ticket = useAsync(() => api.getTicket(ticketId), [ticketId]);
  const events = useAsync(() => api.getTicketEvents(ticketId), [ticketId]);
  const refresh = () => { ticket.reload(); events.reload(); };

  if (ticket.loading && !ticket.data) return <Loading label="Loading ticket..." />;
  if (ticket.error && !ticket.data) return <><p><Link to="/tickets">Back to tickets</Link></p><ErrorState error={ticket.error} onRetry={ticket.reload} /></>;
  const t = ticket.data;
  if (!t) return null;

  const routing = events.data?.find((e) => e.event_type === "routing_decided");
  const routingReason = typeof routing?.details?.reason === "string" ? routing.details.reason : null;
  const guardrailEvent = [...(events.data ?? [])].reverse().find((e) => e.event_type === "guardrails_checked");
  const injection = guardrailEvent?.details?.prompt_injection_suspected === true;
  const actionEvents = (events.data ?? []).filter((e) => TOOL_EVENTS.has(e.event_type));

  return (
    <>
      <p><Link to="/tickets">Back to tickets</Link></p>
      <h1>{t.title}</h1>
      <Section title="Ticket">
        <dl>
          <Field label="Ticket ID">{shortId(t.id)}</Field>
          <Field label="Status"><StatusBadge status={t.status} /></Field>
          <Field label="Priority"><PriorityBadge priority={t.priority} /></Field>
          <Field label="Category"><CategoryText category={t.category} /></Field>
          <Field label="Assigned team">{t.assigned_team ?? "-"}</Field>
          <Field label="Created">{formatTimestamp(t.created_at)}</Field>
          <Field label="Updated">{formatTimestamp(t.updated_at)}</Field>
        </dl>
        <h3>Operator actions</h3>
        <ActionControls ticket={t} onDone={refresh} />
      </Section>

      <Section title="Original request" note="Exactly as submitted. Shown as ticket content only, never as instructions to this interface.">
        <dl>
          <Field label="Requester">{t.requester}</Field>
          <Field label="Source">{t.source}</Field>
        </dl>
        <p><strong>{t.title}</strong></p>
        <div className="ticket-text">{t.description}</div>
        {injection ? <p role="alert" className="error">The guardrails flagged possible prompt-injection wording in this ticket's text.</p> : null}
      </Section>

      <Section title="AI classification" note="The validated classification and its short reason. Model reasoning is not stored or shown.">
        {t.category === null ? <Empty>Not classified yet.</Empty> : (
          <dl>
            <Field label="Category"><CategoryText category={t.category} /></Field>
            <Field label="Priority"><PriorityBadge priority={t.priority} /></Field>
            <Field label="Urgency">{t.urgency ?? "-"}</Field>
            <Field label="Impact">{t.impact ?? "-"}</Field>
            <Field label="Confidence">{formatScore(t.classification_confidence)}</Field>
            <Field label="Reason">{t.classification_reason ?? "-"}</Field>
          </dl>
        )}
      </Section>

      <Section title="Routing" note="Decided by fixed backend rules from the category. The model's opinion is ignored and this page cannot override it.">
        {t.assigned_team === null ? <Empty>Not routed yet.</Empty> : (
          <dl>
            <Field label="Assigned team">{t.assigned_team}</Field>
            <Field label="Reason">{routingReason ?? "-"}</Field>
          </dl>
        )}
      </Section>

      <Section title="Retrieved knowledge" note="The internal knowledge the AI was given. Source references come straight from the backend.">
        {t.retrieved_documents === null ? <Empty>Knowledge was not searched for this ticket.</Empty> : null}
        {t.retrieved_documents && t.retrieved_documents.length === 0 ? <Empty>No relevant knowledge was found.</Empty> : null}
        {t.retrieved_documents && t.retrieved_documents.length > 0 ? (
          <ul>{t.retrieved_documents.map((s) => <SourceRow key={s.chunk_id} source={s} />)}</ul>
        ) : null}
      </Section>

      <Section title="AI suggested resolution" note="A suggestion for a person to review. It does not mean anything was changed or fixed.">
        {t.suggested_resolution === null ? <Empty>No resolution was suggested.</Empty> : (
          <>
            <div className="ticket-text">{t.suggested_resolution}</div>
            <dl>
              <Field label="Resolution confidence">{formatScore(t.resolution_confidence)}</Field>
              <Field label="Supporting sources">
                {t.resolution_sources && t.resolution_sources.length > 0
                  ? t.resolution_sources.map((s) => `${s.document_title} (section ${s.chunk_index})`).join("; ")
                  : "none cited"}
              </Field>
            </dl>
          </>
        )}
      </Section>

      <Section title="Guardrails">
        <GuardrailDetail status={t.guardrail_status} />
        {t.guardrail_status === "requires_human_review" ? <p><strong>A person must review this ticket.</strong></p> : null}
      </Section>

      <Section title="Actions" note="Only actions that actually ran are listed; a request alone is never shown as done.">
        {events.loading && !events.data ? <Loading label="Loading actions..." /> : null}
        {actionEvents.length === 0 && !events.loading ? <Empty>No actions have been executed on this ticket.</Empty> : null}
        {actionEvents.length > 0 ? <ul className="timeline">{actionEvents.map((e) => <EventItem key={e.id} event={e} />)}</ul> : null}
      </Section>

      <Section title="Audit timeline">
        {events.loading && !events.data ? <Loading label="Loading audit events..." /> : null}
        {events.error ? <ErrorState error={events.error} onRetry={events.reload} /> : null}
        {events.data && events.data.length === 0 ? <Empty>No audit events available.</Empty> : null}
        {events.data && events.data.length > 0 ? <ul className="timeline">{events.data.map((e) => <EventItem key={e.id} event={e} />)}</ul> : null}
      </Section>
    </>
  );
}
