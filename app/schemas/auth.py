from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class SessionRead(BaseModel):
    """Who is signed in, and the CSRF token the dashboard must send (header X-CSRF-Token) on every state-changing request."""

    username: str
    role: str
    csrf_token: str
