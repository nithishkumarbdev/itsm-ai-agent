import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, makeTicket, mockBackend, securityTicket } from "../test/fixtures";
import { TicketsPage } from "./TicketsPage";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const page = (items: unknown[], total = items.length) => json(200, { items, total, limit: 25, offset: 0 });
const renderPage = () => render(<MemoryRouter><TicketsPage /></MemoryRouter>);

describe("TicketsPage", () => {
  it("lists tickets from the backend with status, priority and guardrail badges", async () => {
    mockBackend({ "GET /tickets": () => page([makeTicket(), securityTicket()]) });
    renderPage();

    expect(await screen.findByRole("link", { name: "VPN keeps disconnecting" })).toHaveAttribute("href", "/tickets/11111111-1111-4111-8111-111111111111");
    expect(screen.getByText("REVIEW REQUIRED")).toBeInTheDocument();
    expect(screen.getByText("P1")).toBeInTheDocument();
    expect(screen.getByText(/Page 1 of 1 \(2 tickets\)/)).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockBackend({ "GET /tickets": () => page([]) });
    renderPage();

    expect(await screen.findByText("No tickets found.")).toBeInTheDocument();
  });

  it("sends the chosen filter to the backend, not filtering in the browser", async () => {
    const fetchMock = mockBackend({ "GET /tickets": () => page([makeTicket()]) });
    renderPage();
    await screen.findByRole("link", { name: "VPN keeps disconnecting" });
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "awaiting_human" } });

    await waitFor(() => expect(fetchMock.mock.calls.some((c) => (c[0] as string).includes("status=awaiting_human"))).toBe(true));
  });

  it("sends search text and sort order to the backend", async () => {
    const fetchMock = mockBackend({ "GET /tickets": () => page([makeTicket()]) });
    renderPage();
    await screen.findByRole("link", { name: "VPN keeps disconnecting" });
    fireEvent.change(screen.getByLabelText("Search title"), { target: { value: "vpn" } });
    fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "priority" } });

    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((c) => c[0] as string);
      expect(urls.some((u) => u.includes("q=vpn") && u.includes("sort_by=priority"))).toBe(true);
    });
  });

  it("paginates on the server", async () => {
    const fetchMock = mockBackend({ "GET /tickets": () => page([makeTicket()], 60) });
    renderPage();
    expect(await screen.findByText(/Page 1 of 3 \(60 tickets\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() => expect(fetchMock.mock.calls.some((c) => (c[0] as string).includes("offset=25"))).toBe(true));
    expect(await screen.findByText(/Page 2 of 3/)).toBeInTheDocument();
  });

  it("shows a retryable error when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderPage();

    expect(await screen.findByText(/Cannot reach the backend/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
