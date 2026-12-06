"""Endpoints for external automation (n8n). Everything here needs the integration key.

These reuse the same code the dashboard's endpoints use: intake is a ticket insert plus the
usual `ticket_created` audit event, and processing is app.workflow.run_processing. Nothing about
classification, routing, retrieval, resolution or guardrails is decided here or in n8n.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_classification_service, get_resolution_service, get_retrieval_service
from app.api.integration_auth import require_integration_key
from app.api.routes.tickets import get_ticket_or_404
from app.audit import record_event
from app.db.database import get_db
from app.models import AuditEventType, Ticket, TicketStatus
from app.schemas.integration import IntegrationIntakeResponse, IntegrationProcessResponse, IntegrationTicketCreate
from app.services.classification import ClassificationService
from app.services.resolution import ResolutionService
from app.services.retrieval import RetrievalService
from app.workflow import run_processing

router = APIRouter(prefix="/integrations", tags=["integrations"], dependencies=[Depends(require_integration_key)])

AUTH_ERRORS = {401: {"description": "Invalid or missing integration key"}, 503: {"description": "Integration key not configured"}}


def _find_by_event(db: Session, source: str, event_id: str) -> Ticket | None:
    return db.scalar(select(Ticket).where(Ticket.source == source, Ticket.external_event_id == event_id))


@router.post(
    "/tickets",
    response_model=IntegrationIntakeResponse,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "This event was already received; the existing ticket is returned"}, **AUTH_ERRORS},
)
def intake_ticket(payload: IntegrationTicketCreate, response: Response, db: Session = Depends(get_db)):
    """Create a ticket from an external event, at most once per (source, event_id).

    A repeat of the same event (a retry after a timeout, say) returns the existing ticket with
    `duplicate: true` and status 200. A retry racing the original is caught by the database's
    unique constraint, not by a check-then-insert that two requests could both pass.
    """
    existing = _find_by_event(db, payload.source, payload.event_id)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return IntegrationIntakeResponse(ticket=existing, duplicate=True)

    ticket = Ticket(
        source=payload.source, requester=payload.requester, title=payload.title,
        description=payload.description, external_event_id=payload.event_id,
    )
    db.add(ticket)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()  # lost a race with an identical event: return the winner's ticket
        winner = _find_by_event(db, payload.source, payload.event_id)
        if winner is None:  # an integrity error that is not the duplicate-event constraint
            raise
        response.status_code = status.HTTP_200_OK
        return IntegrationIntakeResponse(ticket=winner, duplicate=True)

    record_event(
        db, ticket.id, AuditEventType.TICKET_CREATED, "Ticket created",
        {"source": ticket.source, "channel": "integration", "external_event_id": payload.event_id},
    )
    db.commit()
    db.refresh(ticket)
    return IntegrationIntakeResponse(ticket=ticket, duplicate=False)


@router.post(
    "/tickets/{ticket_id}/process",
    response_model=IntegrationProcessResponse,
    responses={404: {"description": "Ticket not found"}, **AUTH_ERRORS},
)
def process_integration_ticket(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    classifier: ClassificationService = Depends(get_classification_service),
    retriever: RetrievalService = Depends(get_retrieval_service),
    resolver: ResolutionService = Depends(get_resolution_service),
):
    """Process a ticket once. Only a `new` ticket is processed; for any other status (already
    processing, awaiting a human, ...) nothing runs and `processed` is false, so an automated
    retry can never reprocess a ticket or fight a person who is handling it. Retrying a failed
    ticket is an operator action in the dashboard, not an integration's."""
    ticket = get_ticket_or_404(db, ticket_id, lock=True)
    if ticket.status != TicketStatus.NEW.value:
        db.rollback()  # release the row lock
        return IntegrationProcessResponse(ticket=ticket, processed=False)
    return IntegrationProcessResponse(ticket=run_processing(db, ticket, classifier, retriever, resolver), processed=True)
