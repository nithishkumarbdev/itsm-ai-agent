import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { api } from "./api/endpoints";
import { setCsrfToken, setUnauthenticatedHandler } from "./api/client";
import { json, mockBackend } from "./test/fixtures";

const ADMIN = { username: "ada", role: "admin", csrf_token: "csrf-123" };
const OPERATOR = { username: "olga", role: "operator", csrf_token: "csrf-456" };
const NOT_SIGNED_IN = () => json(401, { detail: "Not authenticated." });
const DOCUMENT = {
  id: "d1", title: "Reconnect the VPN", category: "vpn", version: 1, is_active: true, metadata: {},
  created_at: "2026-01-01T10:00:00Z", updated_at: "2026-01-01T10:00:00Z",
};

// "/nope" renders the not-found route, so the sign-in flow is tested without any page fetching data
const renderApp = (path = "/nope") => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
  setUnauthenticatedHandler(null);
  localStorage.clear();
});

async function signIn(username = "ada", password = "a long passphrase") {
  fireEvent.change(await screen.findByLabelText("Username"), { target: { value: username } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("when nobody is signed in", () => {
  it("shows only the sign-in form and asks the backend for nothing but the session", async () => {
    const fetchMock = mockBackend({ "GET /auth/me": NOT_SIGNED_IN });
    renderApp("/tickets");

    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull(); // no menu, no pages
    expect(fetchMock.mock.calls.map(([url]) => new URL(url as string).pathname)).toEqual(["/auth/me"]);
  });

  it("says so when the backend cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderApp();

    expect(await screen.findByRole("status")).toHaveTextContent("Cannot reach the backend");
  });

  it("shows the backend's generic message for a wrong password and clears the field", async () => {
    mockBackend({ "GET /auth/me": NOT_SIGNED_IN, "POST /auth/login": () => json(401, { detail: "Invalid username or password." }) });
    renderApp();

    await signIn("ada", "wrong password");

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });
});

describe("signing in and out", () => {
  it("shows who is signed in, then signs out with the CSRF token", async () => {
    const fetchMock = mockBackend({
      "GET /auth/me": NOT_SIGNED_IN,
      "POST /auth/login": () => json(200, ADMIN),
      "POST /auth/logout": () => new Response(null, { status: 204 }),
    });
    renderApp();

    await signIn();
    expect(await screen.findByTestId("who")).toHaveTextContent("ada (admin)");
    expect(screen.getByRole("navigation")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    const logout = fetchMock.mock.calls.find(([url]) => new URL(url as string).pathname === "/auth/logout")!;
    expect((logout[1] as RequestInit).headers).toMatchObject({ "X-CSRF-Token": "csrf-123" });
  });

  it("restores the session on reload without asking for the password again", async () => {
    mockBackend({ "GET /auth/me": () => json(200, OPERATOR) });
    renderApp();

    expect(await screen.findByTestId("who")).toHaveTextContent("olga (operator)");
  });

  it("keeps neither the CSRF token nor the password in browser storage", async () => {
    mockBackend({ "GET /auth/me": NOT_SIGNED_IN, "POST /auth/login": () => json(200, ADMIN) });
    renderApp();

    await signIn("ada", "a long passphrase");
    await screen.findByTestId("who");

    const stored = JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }) + document.cookie;
    expect(stored).not.toContain("csrf-123");
    expect(stored).not.toContain("a long passphrase");
  });

  it("returns to the sign-in screen, with a notice, when the session ends mid-use", async () => {
    mockBackend({ "GET /auth/me": () => json(200, ADMIN), "GET /tickets/stats": NOT_SIGNED_IN });
    renderApp();
    await screen.findByTestId("who");

    await act(async () => {
      await api.getTicketStats().catch(() => undefined);
    });

    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Your session has ended");
  });
});

describe("what each role is shown (the backend enforces it either way)", () => {
  it("lets an administrator activate and deactivate knowledge documents", async () => {
    mockBackend({ "GET /auth/me": () => json(200, ADMIN), "GET /knowledge": () => json(200, [DOCUMENT]) });
    renderApp("/knowledge");

    expect(await screen.findByRole("button", { name: "Deactivate" })).toBeInTheDocument();
  });

  it("does not offer that to an operator", async () => {
    mockBackend({ "GET /auth/me": () => json(200, OPERATOR), "GET /knowledge": () => json(200, [DOCUMENT]) });
    renderApp("/knowledge");

    expect(await screen.findByText("Reconnect the VPN")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deactivate" })).toBeNull();
    expect(screen.getByText("Administrators only")).toBeInTheDocument();
  });
});
