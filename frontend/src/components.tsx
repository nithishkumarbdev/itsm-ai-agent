import type { ReactNode } from "react";
import { ApiError, messageFor } from "./api/errors";
import { categoryLabel, guardrailExplanation, guardrailLabel, statusLabel } from "./display";
import type { GuardrailStatus, Priority, TicketStatus } from "./types/api";

// Every badge carries a text label: colour is a hint, never the only signal.

export function StatusBadge({ status }: { status: TicketStatus }) {
  return <span className={`badge status-${status}`}>{statusLabel(status)}</span>;
}

export function PriorityBadge({ priority }: { priority: Priority | null }) {
  if (!priority) return <span className="muted">-</span>;
  return <span className={`badge priority-${priority}`}>{priority}</span>;
}

export function GuardrailBadge({ status }: { status: GuardrailStatus | null }) {
  return <span className={`badge guardrail-${status ?? "none"}`}>{guardrailLabel(status)}</span>;
}

export function CategoryText({ category }: { category: string | null }) {
  return <span>{categoryLabel(category)}</span>;
}

export function Section({ title, children, note }: { title: string; children: ReactNode; note?: string }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {note ? <p className="note">{note}</p> : null}
      {children}
    </section>
  );
}

export function Loading({ label }: { label: string }) {
  return <p role="status" className="loading">{label}</p>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const notFound = error instanceof ApiError && error.kind === "not_found";
  return (
    <div role="alert" className="error">
      <strong>{notFound ? "Not found" : "Something went wrong"}</strong>
      <p>{messageFor(error)}</p>
      {onRetry && !notFound ? <button onClick={onRetry}>Retry</button> : null}
    </div>
  );
}

export function GuardrailDetail({ status }: { status: GuardrailStatus | null }) {
  return (
    <div>
      <p><GuardrailBadge status={status} /></p>
      <p>{guardrailExplanation(status)}</p>
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="field">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
