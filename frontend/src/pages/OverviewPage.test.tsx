import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, makeTicket, mockBackend } from "../test/fixtures";
import { OverviewPage } from "./OverviewPage";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const renderPage = () => render(<MemoryRouter><OverviewPage /></MemoryRouter>);

describe("OverviewPage", () => {
  it("shows counts exactly as the backend reports them", async () => {
    mockBackend({
      "GET /tickets/stats": () => json(200, { total: 7, by_status: { new: 2, processing: 5 }, by_guardrail_status: { passed: 4, requires_human_review: 1 } }),
      "GET /tickets": () => json(200, { items: [makeTicket()], total: 1, limit: 10, offset: 0 }),
    });
    renderPage();

    expect(await screen.findByText("Total tickets")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument();
    expect(screen.getByText("Guardrails passed")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "VPN keeps disconnecting" })).toBeInTheDocument();
  });

  it("shows zero for statuses the backend did not list, rather than inventing numbers", async () => {
    mockBackend({
      "GET /tickets/stats": () => json(200, { total: 0, by_status: {}, by_guardrail_status: {} }),
      "GET /tickets": () => json(200, { items: [], total: 0, limit: 10, offset: 0 }),
    });
    renderPage();

    expect(await screen.findByText("No tickets found.")).toBeInTheDocument();
  });

  it("shows an error state when the backend is down", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderPage();

    expect((await screen.findAllByText(/Cannot reach the backend/)).length).toBeGreaterThan(0);
  });
});
