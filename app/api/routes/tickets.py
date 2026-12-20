import uuid
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_classification_service, get_resolution_service, get_retrieval_service
from app.audit import record_event
from app.db.database import get_db
from app.lifecycle import change_status
from app.models import AuditEvent, AuditEventType, Ticket, TicketStatus
from app.schemas.audit_event import AuditEventRead
from app.schemas.classification import Category
from app.schemas.tool import ToolResult
from app.schemas.ticket import StatusUpdate, TicketCreate, TicketListResponse, TicketRead, TicketStats
from app.services.classification import ClassificationService
from app.services.resolution import ResolutionService
from app.services.retrieval import RetrievalService
from app.security.deps import current_principal, require
from app.security.roles import Permission
from app.security.service import Principal
from app.services.routing import Team
from app.tools.base import OPERATOR
from app.tools.executor import execute_tool
from app.workflow import run_processing

router = APIRouter(prefix="/tickets", tags=["tickets"])

NOT_FOUND = {404: {"description": "Ticket not found"}}
INVALID_TRANSITION = {409: {"description": "Status transition not allowed"}}


def get_ticket_or_404(db: Session, ticket_id: uuid.UUID, *, lock: bool = False) -> Ticket:
    """Load a ticket. With lock=True the row is locked until the transaction ends
    (SELECT ... FOR UPDATE), so two concurrent requests cannot both act on the same
    old status."""
    ticket = db.get(Ticket, ticket_id, with_for_update=True if lock else None)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket


@router.post("", response_model=TicketRead, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require(Permission.WORK_TICKETS))])
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db)):
    """Ticket intake. The ticket and its `ticket_created` event are saved in one transaction."""
    ticket = Ticket(**payload.model_dump())
    db.add(ticket)
    db.flush()  # sends the INSERT so the ticket id exists; nothing is committed yet
    record_event(
        db,
        ticket.id,
        AuditEventType.TICKET_CREATED,
        "Ticket created",
        {"source": ticket.source},
    )
    db.commit()
    db.refresh(ticket)
    return ticket


SortField = Literal["created_at", "priority", "status"]

# Secondary tie-breaker is always Ticket.id, so paging through results is stable even when
# many tickets share the same sort value (e.g. the same status or priority).
_SORT_COLUMNS = {"created_at": Ticket.created_at, "priority": Ticket.priority, "status": Ticket.status}


def _ticket_filters(
    stmt,
    *,
    status_: str | None,
    priority: str | None,
    category: str | None,
    assigned_team: str | None,
    guardrail_status: str | None,
    q: str | None,
):
    if status_ is not None:
        stmt = stmt.where(Ticket.status == status_)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority)
    if category is not None:
        stmt = stmt.where(Ticket.category == category)
    if assigned_team is not None:
        stmt = stmt.where(Ticket.assigned_team == assigned_team)
    if guardrail_status is not None:
        stmt = stmt.where(Ticket.guardrail_status == guardrail_status)
    if q:
        stmt = stmt.where(Ticket.title.ilike(f"%{q}%"))
    return stmt


@router.get("", response_model=TicketListResponse)
def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status_: TicketStatus | None = Query(None, alias="status"),
    priority: Literal["P1", "P2", "P3", "P4"] | None = None,
    category: Category | None = None,
    assigned_team: Team | None = None,
    guardrail_status: Literal["passed", "requires_human_review", "ungrounded", "blocked_restricted_content"] | None = None,
    q: str | None = Query(None, max_length=200, description="Case-insensitive substring match on the title"),
    sort_by: SortField = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    db: Session = Depends(get_db),
):
    """List tickets, filtered/sorted/paginated. Every filter is optional; omitting one means
    "any value", not "null" -- there is no way to ask for tickets with, say, no category,
    since that is a backend validation/processing state, not a queue filter an operator needs.
    """
    base = _ticket_filters(
        select(Ticket), status_=status_.value if status_ else None, priority=priority, category=category.value if category else None,
        assigned_team=assigned_team.value if assigned_team else None, guardrail_status=guardrail_status, q=q,
    )
    total = db.scalar(select(func.count()).select_from(base.subquery()))

    column = _SORT_COLUMNS[sort_by]
    order = (column.asc(), Ticket.id.asc()) if sort_dir == "asc" else (column.desc(), Ticket.id.desc())
    items = db.scalars(base.order_by(*order).limit(limit).offset(offset)).all()
    return TicketListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/stats", response_model=TicketStats)
def get_ticket_stats(db: Session = Depends(get_db)):
    """Counts for the dashboard overview, computed by the database. Routed before
    /{ticket_id} so "stats" is never parsed as a ticket id."""
    total = db.scalar(select(func.count()).select_from(Ticket))
    by_status = dict(db.execute(select(Ticket.status, func.count()).group_by(Ticket.status)).all())
    by_guardrail = dict(
        db.execute(
            select(Ticket.guardrail_status, func.count()).where(Ticket.guardrail_status.is_not(None)).group_by(Ticket.guardrail_status)
        ).all()
    )
    return TicketStats(total=total, by_status=by_status, by_guardrail_status=by_guardrail)


@router.get("/{ticket_id}", response_model=TicketRead, responses=NOT_FOUND)
def get_ticket(ticket_id: uuid.UUID, db: Session = Depends(get_db)):
    return get_ticket_or_404(db, ticket_id)


@router.post(
    "/{ticket_id}/status",
    response_model=TicketRead,
    dependencies=[Depends(require(Permission.WORK_TICKETS))],
    responses={**NOT_FOUND, **INVALID_TRANSITION},
)
def update_ticket_status(ticket_id: uuid.UUID, payload: StatusUpdate, db: Session = Depends(get_db)):
    """Move a ticket to another status, only if the lifecycle allows it (see app/lifecycle.py)."""
    ticket = get_ticket_or_404(db, ticket_id, lock=True)
    change_status(db, ticket, payload.status)
    db.commit()
    db.refresh(ticket)
    return ticket


@router.post(
    "/{ticket_id}/process",
    response_model=TicketRead,
    dependencies=[Depends(require(Permission.WORK_TICKETS))],
    responses={**NOT_FOUND, **INVALID_TRANSITION},
)
def process_ticket(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    classifier: ClassificationService = Depends(get_classification_service),
    retriever: RetrievalService = Depends(get_retrieval_service),
    resolver: ResolutionService = Depends(get_resolution_service),
):
    """Process a ticket: `processing`, LLM classification, rule-based routing, knowledge
    retrieval, a grounded resolution suggestion, and a guardrail safety check.

    The LLM only proposes: the classification, and separately a resolution suggestion. The
    backend decides everything operational: the team (`assigned_team`) comes from
    deterministic rules, not the LLM; the resolution is only kept if every source it cites was
    actually retrieved, and its text passes a deterministic safety check (guardrails) before
    it is ever stored.

    `guardrail_status` records the outcome of that check: `passed` (a resolution was generated,
    grounded in real evidence, and its text is safe), `requires_human_review` (a security-
    category ticket -- always, regardless of how good the resolution looks), `ungrounded` (no
    resolution was generated, or it cited no evidence), or `blocked_restricted_content` (the
    resolution's own text recommended something unsafe, so it was discarded). This is a policy
    signal for a later phase to use when deciding auto-resolution eligibility; this endpoint
    does not decide that itself, and no action is ever executed.

    `suggested_resolution` is a suggestion for a person to review, never an executed action:
    the ticket's status is never set to `resolved` by this endpoint. If retrieval found no
    relevant evidence, no resolution is generated at all (`suggested_resolution` stays null)
    rather than inventing one.

    Success: the ticket is returned with its classification, team, retrieved references,
    `guardrail_status`, and (if evidence was found, generation succeeded, and guardrails did
    not block it) a suggested resolution, and stays in `processing`.

    If classification or routing fails, the response is still 200 but the ticket has no new
    classification and its status is `awaiting_human`. If only retrieval fails, the valid
    classification and routing are kept, `retrieved_documents` is null, and the status is
    `awaiting_human`. If resolution generation fails, or guardrails block the generated
    resolution, the valid classification, routing and retrieved evidence are kept,
    `suggested_resolution` is null, and the status is `awaiting_human`. The reason is always in
    the audit events (`classification_failed`, `routing_failed`, `retrieval_failed`,
    `resolution_failed`, or `guardrails_checked`).
    """
    ticket = get_ticket_or_404(db, ticket_id, lock=True)
    return run_processing(db, ticket, classifier, retriever, resolver)


@router.get("/{ticket_id}/events", response_model=list[AuditEventRead], responses=NOT_FOUND)
def list_ticket_events(ticket_id: uuid.UUID, db: Session = Depends(get_db)):
    """The ticket's history, oldest first."""
    get_ticket_or_404(db, ticket_id)
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.ticket_id == ticket_id)
        .order_by(AuditEvent.created_at, AuditEvent.id)
    )
    return db.scalars(stmt).all()


# Which HTTP status a refused or failed tool call gets. The body is always the ToolResult.
_DENIED_STATUS = {"unknown_tool": 404, "invalid_arguments": 422, "actor_not_permitted": 403, "unknown_actor": 403}


@router.post(
    "/{ticket_id}/tools/{tool_name}",
    response_model=ToolResult,
    responses={**NOT_FOUND, 403: {"model": ToolResult}, 422: {"model": ToolResult}, 503: {"model": ToolResult}},
    dependencies=[Depends(require(Permission.WORK_TICKETS))],
)
def run_tool(
    ticket_id: uuid.UUID,
    tool_name: str,
    response: Response,
    arguments: dict[str, Any] = Body(default_factory=dict),
    principal: Principal = Depends(current_principal),
    db: Session = Depends(get_db),
    retriever: RetrievalService = Depends(get_retrieval_service),
):
    """Run ONE allow-listed tool on this ticket as the signed-in person.

    The request body is the tool's arguments. Who is acting comes from the session: a client cannot name an actor or
    claim a role. Only a person calls this; the processing workflow never runs tools by itself. The call always leaves
    exactly one audit event (tool_executed, tool_denied or tool_failed), and a refusal or failure is never reported as success.
    """
    outcome = execute_tool(
        db, ticket_id=ticket_id, tool_name=tool_name, arguments=arguments,
        actor=OPERATOR, retriever=retriever, acting_user=principal.username,
    )
    db.commit()  # the tool's effect and its audit event succeed or fail together; refusals are recorded too
    if outcome.status == "ticket_not_found":
        response.status_code = status.HTTP_404_NOT_FOUND
    elif outcome.status == "denied":
        response.status_code = _DENIED_STATUS.get(outcome.reason, status.HTTP_409_CONFLICT)  # other reasons: a policy refusal
    elif outcome.status == "failed":
        unavailable = (outcome.reason or "").startswith(("embedding_", "index_", "retrieval_"))
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE if unavailable else status.HTTP_500_INTERNAL_SERVER_ERROR
    return ToolResult(status=outcome.status, tool=outcome.tool, reason=outcome.reason, data=outcome.data)
