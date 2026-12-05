import { Link } from "react-router-dom";
import { api } from "../api/endpoints";
import { CategoryText, Empty, ErrorState, GuardrailBadge, Loading, PriorityBadge, Section, StatusBadge } from "../components";
import { formatTimestamp, shortId } from "../display";
import { useAsync } from "../hooks";
import type { GuardrailStatus, TicketStatus } from "../types/api";

const STATUSES: TicketStatus[] = ["new", "processing", "awaiting_human", "resolved", "escalated", "closed"];
const GUARDRAILS: { key: GuardrailStatus; label: string }[] = [
  { key: "passed", label: "Guardrails passed" },
  { key: "requires_human_review", label: "Review required" },
  { key: "ungrounded", label: "Ungrounded" },
  { key: "blocked_restricted_content", label: "Blocked" },
];

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="stat">
      <div className="value">{value}</div>
      <div>{label}</div>
    </div>
  );
}

export function OverviewPage() {
  const stats = useAsync(() => api.getTicketStats(), []);
  const recent = useAsync(() => api.listTickets({ limit: 10 }), []);

  return (
    <>
      <h1>Overview</h1>
      {stats.loading ? <Loading label="Loading ticket counts..." /> : null}
      {stats.error ? <ErrorState error={stats.error} onRetry={stats.reload} /> : null}
      {stats.data ? (
        <>
          <div className="stats">
            <Stat label="Total tickets" value={stats.data.total} />
            {STATUSES.map((s) => (
              <Stat key={s} label={s.replace("_", " ")} value={stats.data!.by_status[s] ?? 0} />
            ))}
          </div>
          <div className="stats">
            {GUARDRAILS.map((g) => (
              <Stat key={g.key} label={g.label} value={stats.data!.by_guardrail_status[g.key] ?? 0} />
            ))}
          </div>
        </>
      ) : null}
      <p className="note">Evaluation metrics are on the Evaluation page. Automation rate is not shown: no phase measures it yet.</p>

      <Section title="Recent tickets">
        {recent.loading ? <Loading label="Loading tickets..." /> : null}
        {recent.error ? <ErrorState error={recent.error} onRetry={recent.reload} /> : null}
        {recent.data && recent.data.items.length === 0 ? <Empty>No tickets found.</Empty> : null}
        {recent.data && recent.data.items.length > 0 ? (
          <table>
            <thead>
              <tr><th>ID</th><th>Title</th><th>Category</th><th>Priority</th><th>Team</th><th>Status</th><th>Guardrails</th><th>Created</th></tr>
            </thead>
            <tbody>
              {recent.data.items.map((t) => (
                <tr key={t.id}>
                  <td>{shortId(t.id)}</td>
                  <td><Link to={`/tickets/${t.id}`}>{t.title}</Link></td>
                  <td><CategoryText category={t.category} /></td>
                  <td><PriorityBadge priority={t.priority} /></td>
                  <td>{t.assigned_team ?? "-"}</td>
                  <td><StatusBadge status={t.status} /></td>
                  <td><GuardrailBadge status={t.guardrail_status} /></td>
                  <td>{formatTimestamp(t.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </Section>
    </>
  );
}
