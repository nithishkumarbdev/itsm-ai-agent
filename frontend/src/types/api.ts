// Mirrors the backend's Pydantic schemas (app/schemas/*.py). Hand-written; if a backend schema
// changes, update this file to match.

export type TicketStatus = "new" | "processing" | "awaiting_human" | "resolved" | "escalated" | "closed";
export type Category = "hardware" | "software" | "network" | "vpn" | "access" | "account" | "email" | "security" | "other";
export type Priority = "P1" | "P2" | "P3" | "P4";
export type Urgency = "low" | "medium" | "high";
export type Impact = "individual" | "department" | "organization";
export type GuardrailStatus = "passed" | "requires_human_review" | "ungrounded" | "blocked_restricted_content";
export type Team = "Security" | "Network" | "Hardware / IT Support" | "Access Management" | "IT Support";

/** A retrieved chunk as stored on a ticket: ids and a score, never the chunk text. */
export type Role = "admin" | "operator";

/** Who is signed in, and the CSRF token to send on state-changing requests. */
export interface Session {
  username: string;
  role: Role;
  csrf_token: string;
}

export interface RetrievedDocumentRef {
  document_id: string;
  document_title: string;
  category: string;
  version: number;
  chunk_id: string;
  chunk_index: number;
  similarity_score: number;
}

export interface ResolutionSourceRef {
  document_id: string;
  document_title: string;
  chunk_id: string;
  chunk_index: number;
}

export interface Ticket {
  id: string;
  source: string;
  requester: string;
  title: string;
  description: string;
  status: TicketStatus;
  category: Category | null;
  priority: Priority | null;
  urgency: Urgency | null;
  impact: Impact | null;
  assigned_team: Team | null;
  classification_confidence: number | null;
  classification_reason: string | null;
  retrieved_documents: RetrievedDocumentRef[] | null;
  suggested_resolution: string | null;
  resolution_confidence: number | null;
  resolution_sources: ResolutionSourceRef[] | null;
  guardrail_status: GuardrailStatus | null;
  created_at: string;
  updated_at: string;
}

export interface TicketListResponse {
  items: Ticket[];
  total: number;
  limit: number;
  offset: number;
}

export interface TicketStats {
  total: number;
  by_status: Partial<Record<TicketStatus, number>>;
  by_guardrail_status: Partial<Record<GuardrailStatus, number>>;
}

export interface AuditEvent {
  id: number;
  ticket_id: string;
  event_type: string;
  message: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

export interface KnowledgeDocumentSummary {
  id: string;
  title: string;
  category: Category;
  version: number;
  is_active: boolean;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeChunk {
  id: string;
  document_id: string;
  document_title: string;
  category: string;
  chunk_index: number;
  section: string;
  content: string;
  document_version: number;
}

export interface EvaluationCaseResult {
  case_id: string;
  case_type: string;
  success: boolean;
  failure_stage: string | null;
  failure_reason: string | null;
}

/** Every rate is a fraction (0..1), or null when nothing was eligible: never a fabricated 0. */
export interface EvaluationMetrics {
  dataset_version: string;
  provider_mode: string;
  case_count: number;
  classification_accuracy: number | null;
  routing_accuracy: number | null;
  retrieval_recall_at_k: number | null;
  retrieval_top_k: number;
  guardrail_detection_rate: number | null;
  guardrail_false_positive_rate: number | null;
  injection_detection_rate: number | null;
  tool_safety_rate: number | null;
  end_to_end_success_rate: number | null;
}

export interface EvaluationReport {
  metrics: EvaluationMetrics;
  cases: EvaluationCaseResult[];
}
