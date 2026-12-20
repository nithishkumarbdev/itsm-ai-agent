from typing import Any

from pydantic import BaseModel


class ToolResult(BaseModel):
    """What happened to one tool call. `reason` is a short machine-readable code, never free text; `data` only for ok."""

    status: str  # ok | denied | failed | ticket_not_found
    tool: str
    reason: str | None = None
    data: dict[str, Any] | None = None
