import { useState } from "react";
import { api } from "../api/endpoints";
import { messageFor } from "../api/errors";
import { useIsAdmin } from "../auth";
import { CategoryText, Empty, ErrorState, Loading } from "../components";
import { formatTimestamp } from "../display";
import { useAsync } from "../hooks";
import type { KnowledgeDocumentSummary } from "../types/api";

function Row({ doc, onChanged }: { doc: KnowledgeDocumentSummary; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isAdmin = useIsAdmin(); // only decides what is shown: the backend refuses this change for anyone else

  async function toggle() {
    setBusy(true);
    setError(null);
    try { await api.setKnowledgeActive(doc.id, !doc.is_active); } catch (e) { setError(messageFor(e)); }
    setBusy(false);
    onChanged();
  }

  return (
    <tr>
      <td>{doc.title}</td>
      <td><CategoryText category={doc.category} /></td>
      <td>{doc.version}</td>
      <td>{doc.is_active ? "Active" : "Inactive"}</td>
      <td>{formatTimestamp(doc.updated_at)}</td>
      <td>
        {isAdmin ? (
          <button disabled={busy} onClick={toggle}>{doc.is_active ? "Deactivate" : "Activate"}</button>
        ) : (
          <span className="muted">Administrators only</span>
        )}
        {error ? <span role="alert" className="muted"> {error}</span> : null}
      </td>
    </tr>
  );
}

export function KnowledgePage() {
  const docs = useAsync(() => api.listKnowledge(), []);
  return (
    <>
      <h1>Knowledge Base</h1>
      <p className="note">Only active documents are used for retrieval. Creating and editing documents is done through the backend API or seed script.</p>
      {docs.loading ? <Loading label="Loading documents..." /> : null}
      {docs.error ? <ErrorState error={docs.error} onRetry={docs.reload} /> : null}
      {docs.data && docs.data.length === 0 ? <Empty>No knowledge documents found. Run the seed script.</Empty> : null}
      {docs.data && docs.data.length > 0 ? (
        <table>
          <thead><tr><th>Title</th><th>Category</th><th>Version</th><th>State</th><th>Updated</th><th>Action</th></tr></thead>
          <tbody>{docs.data.map((d) => <Row key={d.id} doc={d} onChanged={docs.reload} />)}</tbody>
        </table>
      ) : null}
    </>
  );
}
