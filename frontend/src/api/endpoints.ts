import type {
  AuditEvent, Category, EvaluationReport, GuardrailStatus, KnowledgeChunk, KnowledgeDocumentSummary,
  Priority, Session, Team, Ticket, TicketListResponse, TicketStats, TicketStatus,
} from "../types/api";
import { request } from "./client";

export interface TicketListParams {
  limit?: number;
  offset?: number;
  status?: TicketStatus | "";
  priority?: Priority | "";
  category?: Category | "";
  assigned_team?: Team | "";
  guardrail_status?: GuardrailStatus | "";
  q?: string;
  sort_by?: "created_at" | "priority" | "status";
  sort_dir?: "asc" | "desc";
}

// One function per backend endpoint the dashboard actually uses. Nothing speculative.
export const api = {
  login: (username: string, password: string) =>
    request<Session>("/auth/login", { method: "POST", body: { username, password }, anonymous: true }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<Session>("/auth/me", { anonymous: true }),
  listTickets: (params: TicketListParams = {}) => request<TicketListResponse>("/tickets", { query: { ...params } }),
  getTicket: (id: string) => request<Ticket>(`/tickets/${id}`),
  getTicketStats: () => request<TicketStats>("/tickets/stats"),
  getTicketEvents: (id: string) => request<AuditEvent[]>(`/tickets/${id}/events`),
  processTicket: (id: string) => request<Ticket>(`/tickets/${id}/process`, { method: "POST" }),
  changeTicketStatus: (id: string, status: TicketStatus) =>
    request<Ticket>(`/tickets/${id}/status`, { method: "POST", body: { status } }),
  listKnowledge: () => request<KnowledgeDocumentSummary[]>("/knowledge", { query: { limit: 200 } }),
  setKnowledgeActive: (id: string, isActive: boolean) =>
    request<KnowledgeDocumentSummary>(`/knowledge/${id}`, { method: "PATCH", body: { is_active: isActive } }),
  getKnowledgeChunk: (id: string) => request<KnowledgeChunk>(`/knowledge/chunks/${id}`),
  getLatestEvaluation: () => request<EvaluationReport>("/evaluation/latest"),
};
