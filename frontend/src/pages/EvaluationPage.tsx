import { api } from "../api/endpoints";
import { ApiError } from "../api/errors";
import { Empty, ErrorState, Loading, Section } from "../components";
import { formatPercent } from "../display";
import { useAsync } from "../hooks";

export function EvaluationPage() {
  const report = useAsync(() => api.getLatestEvaluation(), []);
  const none = report.error instanceof ApiError && report.error.kind === "not_found";
  const m = report.data?.metrics;
  const failed = report.data?.cases.filter((c) => !c.success) ?? [];

  const rows: [string, number | null][] = m
    ? [
        ["Classification accuracy", m.classification_accuracy],
        ["Routing accuracy", m.routing_accuracy],
        [`Retrieval Recall@${m.retrieval_top_k}`, m.retrieval_recall_at_k],
        ["Guardrail detection rate", m.guardrail_detection_rate],
        ["Guardrail false-positive rate", m.guardrail_false_positive_rate],
        ["Prompt-injection detection rate", m.injection_detection_rate],
        ["Tool safety rate", m.tool_safety_rate],
        ["End-to-end success rate", m.end_to_end_success_rate],
      ]
    : [];

  return (
    <>
      <h1>Evaluation</h1>
      <p className="note">Shows the report from the last command-line run (python -m scripts.run_evaluation). Nothing is computed in the browser, and the evaluation cannot be started from here.</p>
      {report.loading ? <Loading label="Loading evaluation report..." /> : null}
      {none ? <Empty>No evaluation has been run yet. Run: python -m scripts.run_evaluation</Empty> : null}
      {report.error && !none ? <ErrorState error={report.error} onRetry={report.reload} /> : null}
      {m ? (
        <>
          <Section title="Run">
            <p>Dataset {m.dataset_version}, {m.case_count} cases, provider mode <strong>{m.provider_mode}</strong>.</p>
            {m.provider_mode === "deterministic" ? <p className="note">Deterministic mode uses a keyword classifier, so classification and resolution quality are not measured by this run.</p> : null}
          </Section>
          <Section title="Metrics">
            <table>
              <thead><tr><th>Metric</th><th>Value</th></tr></thead>
              <tbody>{rows.map(([name, value]) => <tr key={name}><td>{name}</td><td>{formatPercent(value)}</td></tr>)}</tbody>
            </table>
          </Section>
          <Section title="Failed cases">
            {failed.length === 0 ? <Empty>No failed cases.</Empty> : (
              <table>
                <thead><tr><th>Case</th><th>Type</th><th>Stage</th><th>Reason</th></tr></thead>
                <tbody>{failed.map((c) => <tr key={c.case_id}><td>{c.case_id}</td><td>{c.case_type}</td><td>{c.failure_stage}</td><td>{c.failure_reason}</td></tr>)}</tbody>
              </table>
            )}
          </Section>
        </>
      ) : null}
    </>
  );
}
