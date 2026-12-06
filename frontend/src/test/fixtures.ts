import { vi } from "vitest";
import type { AuditEvent, Ticket } from "../types/api";

// Realistic backend responses (shapes enforced by the Ticket/AuditEvent types). Test-only: the
// real application never contains hard-coded tickets.

export function makeTicket(overrides: Partial<Ticket> = {}): Ticket {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    source: "web", requester: "user@example.com",
    title: "VPN keeps disconnecting", description: "My VPN drops every few minutes.",
    status: "processing",
    category: "vpn", priority: "P2", urgency: "high", impact: "individual",
    assigned_team: "Network", classification_confidence: 0.91, classification_reason: "The ticket describes a VPN problem.",
    retrieved_documents: [{
      document_id: "d1", document_title: "VPN Troubleshooting Guide", category: "vpn", version: 1,
      chunk_id: "c1", chunk_index: 2, similarity_score: 0.89,
    }],
    suggested_resolution: "Restart the VPN client, then check the saved credentials.",
    resolution_confidence: 0.8,
    resolution_sources: [{ document_id: "d1", document_title: "VPN Troubleshooting Guide", chunk_id: "c1", chunk_index: 2 }],
    guardrail_status: "passed",
    created_at: "2026-09-28T09:30:00Z", updated_at: "2026-09-28T09:31:00Z",
    ...overrides,
  };
}

export const securityTicket = (): Ticket =>
  makeTicket({ title: "Someone accessed my account", category: "security", assigned_team: "Security", priority: "P1", guardrail_status: "requires_human_review" });

export function makeEvents(ticketId = "11111111-1111-4111-8111-111111111111"): AuditEvent[] {
  const e = (id: number, event_type: string, message: string, details: AuditEvent["details"] = null): AuditEvent =>
    ({ id, ticket_id: ticketId, event_type, message, details, created_at: `2026-09-28T09:3${id}:00Z` });
  return [
    e(1, "ticket_created", "Ticket created"),
    e(2, "classification_completed", "Ticket classified as vpn"),
    e(3, "routing_decided", "VPN category routed to the Network team.", { reason: "VPN category routed to the Network team.", rule: "category:vpn" }),
    e(4, "knowledge_retrieved", "1 knowledge section retrieved"),
    e(5, "resolution_generated", "Resolution suggested"),
    e(6, "guardrails_checked", "Guardrails checked: passed", { status: "passed", prompt_injection_suspected: false }),
  ];
}

export const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

/** Stub fetch with a handler keyed on "METHOD /path" (query strings ignored). Unknown routes 404. */
export function mockBackend(routes: Record<string, () => Response>) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    const handler = routes[`${init?.method ?? "GET"} ${path}`];
    return handler ? handler() : json(404, { detail: "Not found" });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
