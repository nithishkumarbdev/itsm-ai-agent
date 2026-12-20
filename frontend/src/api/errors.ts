export class ApiError extends Error {
  readonly kind: "unreachable" | "unauthenticated" | "forbidden" | "not_found" | "validation" | "conflict" | "server" | "unexpected";
  readonly status: number | null;

  constructor(kind: ApiError["kind"], message: string, status: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
  }
}

interface FieldError {
  loc: (string | number)[];
  msg: string;
}

/** FastAPI sends `detail` as a string (HTTPException) or a list of field errors (422). */
export function describeErrorBody(body: unknown): string | null {
  if (typeof body !== "object" || body === null || !("detail" in body)) return null;
  const detail = (body as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return (detail as FieldError[])
      .map((e) => {
        const field = e.loc.filter((p) => p !== "body" && p !== "query").join(".");
        return field ? `${field}: ${e.msg}` : e.msg;
      })
      .join("; ");
  }
  return null;
}

export function errorFromResponse(status: number, body: unknown): ApiError {
  const message = describeErrorBody(body);
  if (status === 401) return new ApiError("unauthenticated", message ?? "Please sign in", status);
  if (status === 403) return new ApiError("forbidden", message ?? "Your role may not do that", status);
  if (status === 404) return new ApiError("not_found", message ?? "Not found", status);
  if (status === 409) return new ApiError("conflict", message ?? "That action is not allowed right now", status);
  if (status === 422 || status === 400) return new ApiError("validation", message ?? "The request was not valid", status);
  if (status >= 500) return new ApiError("server", message ?? "The server could not complete the request", status);
  return new ApiError("unexpected", message ?? `Unexpected response (${status})`, status);
}

/** A readable one-liner for any thrown value. Never shows a raw Error message. */
export function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    return error.kind === "unreachable" ? "Cannot reach the backend. Check that it is running and try again." : error.message;
  }
  return "Something unexpected went wrong.";
}
