import { API_BASE_URL } from "./config";
import { ApiError, errorFromResponse } from "./errors";

type Query = Record<string, string | number | boolean | null | undefined>;

/** Pure: `/path?a=1&b=2`, skipping unset values (false and 0 are kept). */
export function buildUrl(baseUrl: string, path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === null || value === undefined || value === "") continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return `${baseUrl}${path}${qs ? `?${qs}` : ""}`;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH";
  query?: Query;
  body?: unknown;
  /** Login and the session check: a 401 there is an answer, not "your session ended". */
  anonymous?: boolean;
}

// The session lives in an HTTP-only cookie the page cannot read. The CSRF token is kept only in memory (never
// localStorage) and sent on every state-changing request; the backend refuses those without it.
let csrfToken: string | null = null;
let onUnauthenticated: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

/** Called when a request gets 401 while signed in: the app returns to the login screen. */
export function setUnauthenticatedHandler(handler: (() => void) | null): void {
  onUnauthenticated = handler;
}

/** The single place the app calls fetch. Every failure becomes an ApiError. */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const url = buildUrl(API_BASE_URL, path, options.query);
  let response: Response;
  try {
    const method = options.method ?? "GET";
    const headers: Record<string, string> = {};
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
    response = await fetch(url, {
      method,
      headers: Object.keys(headers).length > 0 ? headers : undefined,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      credentials: "include", // send the session cookie to the API's origin
    });
  } catch {
    throw new ApiError("unreachable", "Cannot reach the backend");
  }

  if (response.status === 401 && !options.anonymous && onUnauthenticated) onUnauthenticated();
  if (response.status === 204) return undefined as T; // e.g. logout: success with no body

  let parsed: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null; // e.g. a proxy's HTML error page
    }
  }
  if (!response.ok) throw errorFromResponse(response.status, parsed);
  if (parsed === null) throw new ApiError("unexpected", "The server returned an unreadable response", response.status);
  return parsed as T;
}
