import { afterEach, describe, expect, it, vi } from "vitest";
import { request, setCsrfToken, setUnauthenticatedHandler } from "./client";
import { errorFromResponse } from "./errors";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
  setUnauthenticatedHandler(null);
});

function stubFetch(response: () => Response) {
  const fetchMock = vi.fn(async () => response());
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const lastInit = (fetchMock: ReturnType<typeof stubFetch>) => fetchMock.mock.calls.at(-1)![1] as unknown as RequestInit;
const headersOf = (init: RequestInit) => (init.headers ?? {}) as Record<string, string>;

describe("the session cookie", () => {
  it("is sent with every request, reads and writes alike", async () => {
    const fetchMock = stubFetch(() => json(200, { ok: 1 }));
    await request("/tickets");
    expect(lastInit(fetchMock).credentials).toBe("include");
    await request("/tickets", { method: "POST", body: {} });
    expect(lastInit(fetchMock).credentials).toBe("include");
  });
});

describe("the CSRF token", () => {
  it("is sent on every state-changing request once known, and never on a read", async () => {
    const fetchMock = stubFetch(() => json(200, { ok: 1 }));
    setCsrfToken("csrf-abc");
    await request("/tickets");
    expect(headersOf(lastInit(fetchMock))["X-CSRF-Token"]).toBeUndefined();
    await request("/tickets", { method: "POST", body: { a: 1 } });
    expect(headersOf(lastInit(fetchMock))["X-CSRF-Token"]).toBe("csrf-abc");
    await request("/tickets/1/status", { method: "PATCH", body: {} });
    expect(headersOf(lastInit(fetchMock))["X-CSRF-Token"]).toBe("csrf-abc");
    await request("/auth/logout", { method: "POST" }); // a POST with no body still carries it
    expect(headersOf(lastInit(fetchMock))["X-CSRF-Token"]).toBe("csrf-abc");
  });

  it("is not sent after sign-out, and never appears in a URL", async () => {
    const fetchMock = stubFetch(() => json(200, { ok: 1 }));
    setCsrfToken("csrf-abc");
    setCsrfToken(null);
    await request("/tickets", { method: "POST", body: {} });
    expect(headersOf(lastInit(fetchMock))["X-CSRF-Token"]).toBeUndefined();
    setCsrfToken("csrf-abc");
    await request("/tickets", { method: "POST", body: {}, query: { q: "x" } });
    expect(String(fetchMock.mock.calls.at(-1)![0])).not.toContain("csrf-abc");
  });
});

describe("a session that ends", () => {
  it("calls the sign-out handler on a 401", async () => {
    const handler = vi.fn();
    setUnauthenticatedHandler(handler);
    stubFetch(() => json(401, { detail: "Not authenticated." }));
    await expect(request("/tickets")).rejects.toMatchObject({ kind: "unauthenticated" });
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("does not for the login and session-check calls, where a 401 is simply the answer", async () => {
    const handler = vi.fn();
    setUnauthenticatedHandler(handler);
    stubFetch(() => json(401, { detail: "Invalid username or password." }));
    await expect(request("/auth/login", { method: "POST", body: {}, anonymous: true })).rejects.toMatchObject({ kind: "unauthenticated" });
    expect(handler).not.toHaveBeenCalled();
  });

  it("does not for other failures", async () => {
    const handler = vi.fn();
    setUnauthenticatedHandler(handler);
    for (const status of [403, 404, 409, 422, 500]) {
      stubFetch(() => json(status, { detail: "x" }));
      await expect(request("/tickets")).rejects.toBeInstanceOf(Error);
    }
    expect(handler).not.toHaveBeenCalled();
  });
});

describe("responses", () => {
  it("accepts a 204 with no body (sign-out) as success", async () => {
    stubFetch(() => new Response(null, { status: 204 }));
    await expect(request("/auth/logout", { method: "POST" })).resolves.toBeUndefined();
  });

  it("still never treats an empty 200 as success", async () => {
    stubFetch(() => new Response("", { status: 200 }));
    await expect(request("/x")).rejects.toMatchObject({ kind: "unexpected" });
  });

  it("maps 401 and 403 to their own kinds, using the backend's message", () => {
    expect(errorFromResponse(401, { detail: "Invalid username or password." })).toMatchObject({
      kind: "unauthenticated", message: "Invalid username or password.",
    });
    expect(errorFromResponse(403, { detail: "Your role may not do this." }).kind).toBe("forbidden");
    expect(errorFromResponse(403, null).message).toBe("Your role may not do that");
  });
});
