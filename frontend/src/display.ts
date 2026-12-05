// Pure display helpers. No decisions are made here: every value shown is what the backend reported.
import type { GuardrailStatus, TicketStatus } from "./types/api";

const STATUS_LABELS: Record<TicketStatus, string> = {
  new: "NEW", processing: "PROCESSING", awaiting_human: "AWAITING HUMAN",
  resolved: "RESOLVED", escalated: "ESCALATED", closed: "CLOSED",
};
export const statusLabel = (s: TicketStatus): string => STATUS_LABELS[s] ?? String(s).toUpperCase();

const GUARDRAIL_LABELS: Record<GuardrailStatus, string> = {
  passed: "PASSED", requires_human_review: "REVIEW REQUIRED",
  ungrounded: "UNGROUNDED", blocked_restricted_content: "BLOCKED",
};
/** A ticket the guardrails never checked is "NOT CHECKED", never "PASSED". */
export const guardrailLabel = (s: GuardrailStatus | null): string =>
  s === null ? "NOT CHECKED" : (GUARDRAIL_LABELS[s] ?? String(s).toUpperCase());

export function guardrailExplanation(s: GuardrailStatus | null): string {
  switch (s) {
    case "passed": return "A resolution was generated, grounded in cited evidence, and its text passed the safety check.";
    case "requires_human_review": return "Security-category tickets always require a person to review them.";
    case "ungrounded": return "No resolution was generated, or it cited no supporting knowledge.";
    case "blocked_restricted_content": return "The generated resolution recommended something unsafe and was discarded.";
    default: return "This ticket has not reached the guardrail check yet.";
  }
}

export function categoryLabel(category: string | null): string {
  if (!category) return "-";
  return category === "vpn" ? "VPN" : category.charAt(0).toUpperCase() + category.slice(1);
}

/** A fraction as a percentage with one decimal. null stays "not measured", never 0%. */
export const formatPercent = (v: number | null): string => (v === null ? "not measured" : `${(v * 100).toFixed(1)}%`);
export const formatScore = (v: number | null): string => (v === null ? "-" : v.toFixed(2));

export function formatTimestamp(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
export function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString(undefined, { timeStyle: "medium" });
}
export const shortId = (id: string): string => id.slice(0, 8);
export const eventLabel = (type: string): string => type.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
export const pageCount = (total: number, limit: number): number => Math.max(1, Math.ceil(total / limit));
