import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type TicketListParams } from "../api/endpoints";
import { CategoryText, Empty, ErrorState, GuardrailBadge, Loading, PriorityBadge, StatusBadge } from "../components";
import { formatTimestamp, pageCount, shortId } from "../display";
import { useAsync } from "../hooks";

const PAGE_SIZE = 25;

// Filter options are the backend's own vocabularies; the backend validates every value.
const STATUS_OPTIONS = ["new", "processing", "awaiting_human", "resolved", "escalated", "closed"] as const;
const PRIORITY_OPTIONS = ["P1", "P2", "P3", "P4"] as const;
const CATEGORY_OPTIONS = ["hardware", "software", "network", "vpn", "access", "account", "email", "security", "other"] as const;
const TEAM_OPTIONS = ["Security", "Network", "Hardware / IT Support", "Access Management", "IT Support"] as const;
const GUARDRAIL_OPTIONS = ["passed", "requires_human_review", "ungrounded", "blocked_restricted_content"] as const;

function Select({ label, value, options, onChange }: { label: string; value: string; options: readonly string[]; onChange: (v: string) => void }) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Any</option>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </label>
  );
}

export function TicketsPage() {
  const [filters, setFilters] = useState<TicketListParams>({ sort_by: "created_at", sort_dir: "desc" });
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);

  const set = (patch: TicketListParams) => { setFilters((f) => ({ ...f, ...patch })); setPage(0); };
  const query: TicketListParams = { ...filters, q: search, limit: PAGE_SIZE, offset: page * PAGE_SIZE };
  const list = useAsync(() => api.listTickets(query), [JSON.stringify(query)]);
  const pages = list.data ? pageCount(list.data.total, PAGE_SIZE) : 1;

  return (
    <>
      <h1>Tickets</h1>
      <div className="filters" role="search">
        <label>
          Search title
          <input value={search} onChange={(e) => { setSearch(e.target.value); setPage(0); }} />
        </label>
        <Select label="Status" value={filters.status ?? ""} options={STATUS_OPTIONS} onChange={(v) => set({ status: v as TicketListParams["status"] })} />
        <Select label="Priority" value={filters.priority ?? ""} options={PRIORITY_OPTIONS} onChange={(v) => set({ priority: v as TicketListParams["priority"] })} />
        <Select label="Category" value={filters.category ?? ""} options={CATEGORY_OPTIONS} onChange={(v) => set({ category: v as TicketListParams["category"] })} />
        <Select label="Team" value={filters.assigned_team ?? ""} options={TEAM_OPTIONS} onChange={(v) => set({ assigned_team: v as TicketListParams["assigned_team"] })} />
        <Select label="Guardrails" value={filters.guardrail_status ?? ""} options={GUARDRAIL_OPTIONS} onChange={(v) => set({ guardrail_status: v as TicketListParams["guardrail_status"] })} />
        <label>
          Sort by
          <select value={filters.sort_by} onChange={(e) => set({ sort_by: e.target.value as TicketListParams["sort_by"] })}>
            <option value="created_at">Created</option>
            <option value="priority">Priority</option>
            <option value="status">Status</option>
          </select>
        </label>
        <label>
          Order
          <select value={filters.sort_dir} onChange={(e) => set({ sort_dir: e.target.value as TicketListParams["sort_dir"] })}>
            <option value="desc">Descending</option>
            <option value="asc">Ascending</option>
          </select>
        </label>
      </div>

      {list.loading ? <Loading label="Loading tickets..." /> : null}
      {list.error ? <ErrorState error={list.error} onRetry={list.reload} /> : null}
      {list.data && list.data.items.length === 0 ? <Empty>No tickets found.</Empty> : null}
      {list.data && list.data.items.length > 0 ? (
        <table>
          <thead>
            <tr><th>ID</th><th>Title</th><th>Category</th><th>Priority</th><th>Team</th><th>Status</th><th>Guardrails</th><th>Created</th></tr>
          </thead>
          <tbody>
            {list.data.items.map((t) => (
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
      {list.data ? (
        <div className="pager">
          <button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</button>
          <span>Page {page + 1} of {pages} ({list.data.total} tickets)</span>
          <button disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>Next</button>
        </div>
      ) : null}
    </>
  );
}
