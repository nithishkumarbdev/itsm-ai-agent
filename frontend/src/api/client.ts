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
}

/** The single place the app calls fetch. Every failure becomes an ApiError. */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const url = buildUrl(API_BASE_URL, path, options.query);
  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      headers: options.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new ApiError("unreachable", "Cannot reach the backend");
  }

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
