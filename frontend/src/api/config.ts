// The only place the backend's address is decided. VITE_* values are public: no secrets.
const DEFAULT_API_BASE_URL = "http://localhost:8000";

/** Pure, so it is testable without Vite. */
export function resolveApiBaseUrl(env: { VITE_API_BASE_URL?: string }): string {
  const configured = env.VITE_API_BASE_URL?.trim();
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, "");
}

export const API_BASE_URL = resolveApiBaseUrl(
  (import.meta as unknown as { env?: { VITE_API_BASE_URL?: string } }).env ?? {},
);
