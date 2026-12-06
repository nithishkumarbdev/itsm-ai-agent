from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.ticket import TicketRead, TicketSource


class IntegrationTicketCreate(BaseModel):
    """An external event asking for a ticket. Like TicketCreate, extra="forbid": the sender
    cannot set category, team, status, guardrail fields or anything else the backend decides."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "event_id": "web-form-000123",
                    "source": "web",
                    "requester": "employee@example.com",
                    "title": "VPN keeps disconnecting",
                    "description": "My VPN disconnects every few minutes.",
                }
            ]
        },
    )

    event_id: str = Field(min_length=1, max_length=200, description="Unique id of the external event; makes retries safe.")
    source: TicketSource
    requester: EmailStr
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=5000)

    @field_validator("event_id")
    @classmethod
    def event_id_is_printable(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("must contain only printable characters")
        return value

    @field_validator("title", "description")
    @classmethod
    def must_contain_text(cls, value: str) -> str:
        if not any(ch.isalnum() for ch in value):
            raise ValueError("must contain at least one letter or digit")
        return value


class IntegrationIntakeResponse(BaseModel):
    """`duplicate` is true when this event id was already received: the existing ticket is
    returned unchanged and nothing new was created."""

    ticket: TicketRead
    duplicate: bool


class IntegrationProcessResponse(BaseModel):
    """`processed` is false when the ticket was not in `new` status, so processing was not run
    again. The current ticket is returned either way; a retried call can never reprocess."""

    ticket: TicketRead
    processed: bool
