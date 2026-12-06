import { afterEach, describe, expect, it, vi } from "vitest";
import { buildUrl, request } from "./client";
import { resolveApiBaseUrl } from "./config";
import { describeErrorBody, errorFromResponse, messageFor, ApiError } from "./errors";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
afterEach(() => vi.unstubAllGlobals());

describe("resolveApiBaseUrl", () => {
  it("defaults to localhost:8000", () => expect(resolveApiBaseUrl({})).toBe("http://localhost:8000"));
  it("uses the override and trims trailing slashes", () =>
    expect(resolveApiBaseUrl({ VITE_API_BASE_URL: "http://api:9000//" })).toBe("http://api:9000"));
  it("ignores a blank override", () => expect(resolveApiBaseUrl({ VITE_API_BASE_URL: "  " })).toBe("http://localhost:8000"));
});

describe("buildUrl", () => {
  it("skips unset values but keeps 0 and false", () => {
    expect(buildUrl("http://x", "/t", { status: "new", priority: "", q: undefined, offset: 0 })).toBe("http://x/t?status=new&offset=0");
    expect(buildUrl("http://x", "/k", { is_active: false })).toBe("http://x/k?is_active=false");
  });
  it("encodes special characters", () => expect(buildUrl("http://x", "/t", { q: "a b&c" })).toBe("http://x/t?q=a+b%26c"));
});

describe("error handling", () => {
  it("reads string and list details", () => {
    expect(describeErrorBody({ detail: "nope" })).toBe("nope");
    expect(describeErrorBody({ detail: [{ loc: ["body", "title"], msg: "Field required" }] })).toBe("title: Field required");
    expect(describeErrorBody({})).toBeNull();
  });
  it("maps statuses to kinds", () => {
    expect(errorFromResponse(404, null).kind).toBe("not_found");
    expect(errorFromResponse(409, { detail: "bad move" }).message).toBe("bad move");
    expect(errorFromResponse(422, null).kind).toBe("validation");
    expect(errorFromResponse(500, null).message).toBe("The server could not complete the request");
  });
  it("never shows a raw error message", () => expect(messageFor(new Error("stack secret"))).toBe("Something unexpected went wrong."));
});

describe("request", () => {
  it("returns parsed JSON from the configured base URL", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, { ok: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await request("/health")).toEqual({ ok: 1 });
    expect(fetchMock.mock.calls[0][0]).toBe("http://localhost:8000/health");
  });
  it("turns a network failure into an unreachable error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(request("/health")).rejects.toMatchObject({ kind: "unreachable" });
  });
  it("turns 404 and 409 into typed errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(404, { detail: "Ticket not found" })));
    await expect(request("/tickets/x")).rejects.toMatchObject({ kind: "not_found", message: "Ticket not found" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(409, { detail: "closed -> processing" })));
    await expect(request("/x", { method: "POST" })).rejects.toMatchObject({ kind: "conflict" });
  });
  it("never treats a non-JSON 200 as success", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>oops</html>", { status: 200 })));
    await expect(request("/x")).rejects.toBeInstanceOf(ApiError);
  });
  it("survives a proxy's HTML error page", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>502</html>", { status: 502 })));
    await expect(request("/x")).rejects.toMatchObject({ kind: "server" });
  });
});
