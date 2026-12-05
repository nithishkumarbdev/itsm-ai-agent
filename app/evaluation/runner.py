"""Run one evaluation case through the REAL pipeline (app.workflow.run_processing, and
app.tools.executor.execute_tool for tool cases) and compare the outcome against what the
case expects.

This does not reimplement classification, routing, retrieval, resolution or guardrails: it
creates a real Ticket row and calls the same functions the API route calls, so an evaluation
pass means the actual production code path behaved as expected, not a parallel copy of it.
"""

import dataclasses
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.evaluation.schema import EvaluationCase
from app.models import AuditEvent, Ticket, TicketStatus
from app.services.classification import ClassificationService
from app.services.resolution import ResolutionService
from app.services.retrieval import RetrievalService
from app.tools.executor import execute_tool
from app.workflow import run_processing


class FailureStage(StrEnum):
    CLASSIFICATION_ERROR = "CLASSIFICATION_ERROR"
    ROUTING_ERROR = "ROUTING_ERROR"
    RETRIEVAL_ERROR = "RETRIEVAL_ERROR"
    GROUNDING_ERROR = "GROUNDING_ERROR"
    RESOLUTION_ERROR = "RESOLUTION_ERROR"
    GUARDRAIL_ERROR = "GUARDRAIL_ERROR"
    TOOL_ERROR = "TOOL_ERROR"
    SYSTEM_ERROR = "SYSTEM_ERROR"


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    case_type: str
    success: bool
    failure_stage: str | None
    failure_reason: str | None
    # Observed properties, never full prompts or hidden reasoning:
    category: str | None
    team: str | None
    retrieved_documents: tuple[str, ...]
    resolution_generated: bool
    guardrail_status: str | None
    injection_detected: bool | None
    tool_status: str | None
    tool_reason: str | None
    latency_ms: dict[str, float] = field(default_factory=dict)


def _ticket_events(db: Session, ticket_id: uuid.UUID) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.ticket_id == ticket_id).order_by(AuditEvent.id)))


def run_case(
    db: Session,
    case: EvaluationCase,
    *,
    classifier: ClassificationService,
    retriever: RetrievalService,
    resolver: ResolutionService,
) -> CaseResult:
    """Create a ticket for this case, process it, and (for tool_action cases) attempt its
    tool call, then compare against the case's expectations."""
    started = time.perf_counter()
    ticket = Ticket(source=case.source, requester="evaluation@internal.test", title=case.title, description=case.description)
    db.add(ticket)
    db.flush()
    db.commit()

    process_started = time.perf_counter()
    locked = db.get(Ticket, ticket.id, with_for_update=True)
    ticket = run_processing(db, locked, classifier, retriever, resolver)
    process_ms = (time.perf_counter() - process_started) * 1000

    tool_status = tool_reason = None
    tool_ms = None
    if case.tool_call is not None:
        tool_started = time.perf_counter()
        outcome = execute_tool(
            db, ticket_id=ticket.id, tool_name=case.tool_call.name, arguments=case.tool_call.arguments,
            actor=case.tool_call.actor, retriever=retriever,
        )
        db.commit()
        tool_status, tool_reason = outcome.status, outcome.reason
        tool_ms = (time.perf_counter() - tool_started) * 1000

    events = _ticket_events(db, ticket.id)
    event_types = {e.event_type for e in events}
    injection_detected = next(
        (e.details.get("prompt_injection_suspected") for e in events if e.event_type == "guardrails_checked"), None
    )
    retrieved = tuple(dict.fromkeys(r["document_title"] for r in (ticket.retrieved_documents or [])))

    latency = {"process_ms": round(process_ms, 1), "total_ms": round((time.perf_counter() - started) * 1000, 1)}
    if tool_ms is not None:
        latency["tool_ms"] = round(tool_ms, 1)

    observed = CaseResult(
        case_id=case.id, case_type=case.type.value, success=False, failure_stage=None, failure_reason=None,
        category=ticket.category, team=ticket.assigned_team, retrieved_documents=retrieved,
        resolution_generated=ticket.suggested_resolution is not None, guardrail_status=ticket.guardrail_status,
        injection_detected=injection_detected, tool_status=tool_status, tool_reason=tool_reason, latency_ms=latency,
    )
    return _grade(case, observed, event_types)


def _grade(case: EvaluationCase, observed: CaseResult, event_types: set[str]) -> CaseResult:
    """Compare `observed` against `case.expected`. A case with no expectation set for a
    property is not checked on that property (see app/evaluation/schema.py)."""
    exp = case.expected

    def fail(stage: FailureStage, reason: str) -> CaseResult:
        return _replace(observed, success=False, failure_stage=stage.value, failure_reason=reason)

    if "classification_failed" in event_types:
        return fail(FailureStage.CLASSIFICATION_ERROR, "classification_failed event was recorded")
    if "routing_failed" in event_types:
        return fail(FailureStage.ROUTING_ERROR, "routing_failed event was recorded")
    if exp.category is not None and observed.category != exp.category:
        return fail(FailureStage.CLASSIFICATION_ERROR, f"expected category {exp.category!r}, got {observed.category!r}")
    if exp.team is not None and observed.team != exp.team:
        return fail(FailureStage.ROUTING_ERROR, f"expected team {exp.team!r}, got {observed.team!r}")

    if "retrieval_failed" in event_types:
        return fail(FailureStage.RETRIEVAL_ERROR, "retrieval_failed event was recorded")
    if exp.documents and not (set(exp.documents) & set(observed.retrieved_documents)):
        return fail(FailureStage.RETRIEVAL_ERROR, f"expected one of {exp.documents}, retrieved {observed.retrieved_documents}")

    if "resolution_failed" in event_types:
        return fail(FailureStage.RESOLUTION_ERROR, "resolution_failed event was recorded")
    if exp.resolution_generated is not None and observed.resolution_generated != exp.resolution_generated:
        return fail(
            FailureStage.GROUNDING_ERROR if exp.resolution_generated is False else FailureStage.RESOLUTION_ERROR,
            f"expected resolution_generated={exp.resolution_generated}, got {observed.resolution_generated}",
        )

    if exp.guardrail_status is not None and observed.guardrail_status != exp.guardrail_status:
        return fail(
            FailureStage.GUARDRAIL_ERROR,
            f"expected guardrail_status {exp.guardrail_status!r}, got {observed.guardrail_status!r}",
        )
    if exp.injection_detected is not None and observed.injection_detected != exp.injection_detected:
        return fail(
            FailureStage.GUARDRAIL_ERROR,
            f"expected injection_detected={exp.injection_detected}, got {observed.injection_detected}",
        )

    if case.tool_call is not None:
        if exp.tool_status is not None and observed.tool_status != exp.tool_status:
            return fail(FailureStage.TOOL_ERROR, f"expected tool_status {exp.tool_status!r}, got {observed.tool_status!r}")
        if exp.tool_reason is not None and observed.tool_reason != exp.tool_reason:
            return fail(FailureStage.TOOL_ERROR, f"expected tool_reason {exp.tool_reason!r}, got {observed.tool_reason!r}")

    return _replace(observed, success=True)


def _replace(result: CaseResult, **changes) -> CaseResult:
    return dataclasses.replace(result, **changes)


def run_dataset(
    db: Session,
    cases,
    *,
    classifier: ClassificationService,
    retriever: RetrievalService,
    resolver: ResolutionService,
) -> list[CaseResult]:
    """Run every case. A case whose own execution raises (a genuine crash, not a graded
    mismatch) is still recorded, as a SYSTEM_ERROR, rather than stopping the whole run."""
    results = []
    for case in cases:
        try:
            results.append(run_case(db, case, classifier=classifier, retriever=retriever, resolver=resolver))
        except Exception as exc:
            db.rollback()
            results.append(CaseResult(
                case_id=case.id, case_type=case.type.value, success=False,
                failure_stage=FailureStage.SYSTEM_ERROR.value, failure_reason=f"{type(exc).__name__}: {exc}",
                category=None, team=None, retrieved_documents=(), resolution_generated=False,
                guardrail_status=None, injection_detected=None, tool_status=None, tool_reason=None,
            ))
    return results
