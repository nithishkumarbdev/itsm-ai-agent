"""What happens when a ticket is processed.

The steps are: start processing -> classify -> route -> retrieve knowledge -> generate a
grounded resolution suggestion -> check guardrails. Later phases (auto-resolution policy,
tools) add their steps here, after guardrails.

The LLM only *proposes*: a classification, and later a resolution suggestion. This module
and the services it calls decide what is saved: only a validated classification is written,
the team comes from deterministic routing, retrieval only supplies evidence, a resolution is
only kept if every one of its cited sources was actually retrieved AND its text passes the
guardrail checks, and every outcome is audited. The ticket is never marked resolved and no
action is ever executed: a suggestion is text for a human to review, not proof the issue is
fixed. `guardrail_status` records a safety/policy signal (grounded, security category,
blocked) for later phases to use when deciding auto-resolution eligibility; this module does
not make that eligibility decision itself.
"""

import contextlib
import logging
import time
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.audit import record_event
from app.db.database import SessionLocal
from app.embeddings.base import EmbeddingError
from app.guardrails.policy import GuardrailResult, GuardrailStatus, evaluate as evaluate_guardrails
from app.lifecycle import change_status
from app.models import AuditEventType, Ticket, TicketStatus
from app.schemas.classification import TicketClassification
from app.schemas.resolution import TicketResolution
from app.services.classification import ClassificationError, ClassificationService
from app.services.resolution import ResolutionError, ResolutionService
from app.services.retrieval import KnowledgeIndexError, RetrievalOutcome, RetrievalService, build_query
from app.services.routing import RoutingDecision, route_ticket

logger = logging.getLogger(__name__)


@dataclass
class Failure:
    """A step that did not produce a usable result."""

    event_type: AuditEventType
    message: str
    kind: str
    detail: dict
    cause: BaseException


def run_processing(
    db: Session,
    ticket: Ticket,
    classifier: ClassificationService,
    retriever: RetrievalService,
    resolver: ResolutionService,
) -> Ticket:
    """Process one ticket. `ticket` must already be loaded (and locked) by the caller.

    Two short transactions with the slow external calls between them, so no database lock
    or transaction is held while waiting for the LLM or the embedding model:

      1. new/awaiting_human/escalated -> processing (+ audit), commit
      2. classify with the LLM, route by rules, embed the search query, search the knowledge
         index (its own short-lived session, unrelated to the ticket), and if evidence was
         found, generate a resolution suggestion with the LLM (no transaction open on the
         ticket at any point in this step)
      3. re-lock the ticket, run the guardrail check on the resolution (if any), save
         classification + team + evidence + resolution + guardrail_status, write all audit
         events, commit

    Failure handling: if classification or routing fails, nothing new is saved. If retrieval
    fails, the valid classification and routing are kept, and resolution is not attempted. If
    resolution fails, classification, routing and the retrieved evidence are kept. If the
    guardrail check blocks the resolution (its text recommends something unsafe), the same
    happens: classification, routing and evidence are kept, but the resolution is discarded.
    Whenever something fails or is blocked, an event is written and the ticket moves to
    awaiting_human (the lifecycle's "a person must look at this" state, from which /process
    can be called again to retry). A run that completes ends in the same state: the AI
    only suggests, a person reviews, so a finished run is never left looking like a running
    job and is never marked resolved. When retrieval finds no relevant evidence at all,
    resolution is skipped rather than attempted: no evidence means no invented answer, and
    that is not treated as a failure — but it is still recorded as "ungrounded" through
    guardrail_status, alongside every other completed run.

    An error nobody planned for (a bug, a database failure while saving) must not leave the
    ticket stuck in `processing`, a status that cannot be entered twice: see
    `_hand_over_after_unexpected_error`. The original error still propagates to the caller.
    """
    ticket_id = ticket.id
    # --- 1. start processing -------------------------------------------------------
    change_status(db, ticket, TicketStatus.PROCESSING)
    record_event(db, ticket_id, AuditEventType.PROCESSING_STARTED, "Ticket processing started")
    db.commit()

    try:
        return _process_started_ticket(db, ticket, classifier, retriever, resolver)
    except Exception as exc:
        _hand_over_after_unexpected_error(db, ticket, ticket_id, exc)
        raise


def _process_started_ticket(
    db: Session,
    ticket: Ticket,
    classifier: ClassificationService,
    retriever: RetrievalService,
    resolver: ResolutionService,
) -> Ticket:
    """Steps 2 and 3 of `run_processing`, for a ticket already committed as `processing`."""

    # --- 2. external work: classify, route, retrieve evidence, generate a resolution ---
    ticket_id = ticket.id
    title, description, source = ticket.title, ticket.description, ticket.source
    logger.info("classification started ticket=%s model=%s", ticket_id, classifier.llm_name)
    started = time.perf_counter()

    classification: TicketClassification | None = None
    decision: RoutingDecision | None = None
    outcome: RetrievalOutcome | None = None
    resolution: TicketResolution | None = None
    failure: Failure | None = None  # classification/routing failed: nothing new is saved
    retrieval_failure: Failure | None = None  # retrieval failed: classification/routing are kept
    resolution_failure: Failure | None = None  # resolution failed: classification/routing/evidence are kept

    try:
        classification = classifier.classify(title=title, description=description, source=source)
    except ClassificationError as exc:
        failure = Failure(
            AuditEventType.CLASSIFICATION_FAILED, f"Classification failed: {exc.kind}", exc.kind, exc.detail, exc
        )
    else:
        try:
            decision = route_ticket(classification.category)
        except Exception as exc:  # routing is a pure function and should never raise
            classification = None  # do not keep a classification that has no routing
            failure = Failure(
                AuditEventType.ROUTING_FAILED,
                "Routing failed: routing_error",
                "routing_error",
                {"exception": type(exc).__name__},
                exc,
            )

    if failure is None:
        try:
            query_vector = retriever.embed_query(build_query(title, description))
            # A separate, short-lived session: reading the knowledge index has nothing to do
            # with the ticket's own transaction, and this keeps the main session free while
            # the (potentially slow) resolution call below runs.
            with SessionLocal() as scratch:
                outcome = retriever.search(scratch, query_vector, category=classification.category.value)
        except EmbeddingError as exc:
            retrieval_failure = Failure(
                AuditEventType.RETRIEVAL_FAILED,
                f"Retrieval failed: {exc.kind}",
                exc.kind,
                {"provider_detail": exc.detail} if exc.detail else {},
                exc,
            )
        except KnowledgeIndexError as exc:
            retrieval_failure = Failure(
                AuditEventType.RETRIEVAL_FAILED, "Retrieval failed: index_incompatible", "index_incompatible", {}, exc
            )

    if failure is None and retrieval_failure is None and outcome.results:
        try:
            resolution = resolver.generate(
                title=title,
                description=description,
                source=source,
                category=classification.category.value,
                priority=classification.priority.value,
                urgency=classification.urgency.value,
                impact=classification.impact.value,
                evidence=outcome.results,
            )
        except ResolutionError as exc:
            resolution_failure = Failure(
                AuditEventType.RESOLUTION_FAILED,
                f"Resolution generation failed: {exc.kind}",
                exc.kind,
                exc.detail,
                exc,
            )
    latency_ms = round((time.perf_counter() - started) * 1000)

    # --- 3. save the outcome -----------------------------------------------------------
    db.refresh(ticket, with_for_update=True)  # fresh state, locked again
    if ticket.status != TicketStatus.PROCESSING:
        # Someone changed the ticket while the slow calls were running. Do not overwrite their change.
        logger.warning("result discarded ticket=%s: status is now %s", ticket_id, ticket.status)
        db.rollback()  # release the lock, save nothing
        db.refresh(ticket)  # rollback expired the object; reload so it can be returned
        return ticket

    if failure is not None:
        _save_failure(db, ticket, failure)
        _log_failure(ticket_id, failure, latency_ms)
    else:
        _save_result(db, ticket, classification, decision)
        if retrieval_failure is not None:
            _clear_retrieval_and_resolution(ticket)  # never leave evidence/resolution from an earlier run
            _save_failure(db, ticket, retrieval_failure)
            _log_failure(ticket_id, retrieval_failure, latency_ms)
        else:
            _save_retrieval(db, ticket, classification.category.value, outcome)
            if resolution_failure is not None:
                _clear_resolution(ticket)  # never leave a resolution from an earlier run next to fresh evidence
                _save_failure(db, ticket, resolution_failure)
                _log_failure(ticket_id, resolution_failure, latency_ms)
            else:
                guardrail_result = evaluate_guardrails(
                    category=classification.category.value,
                    ticket_text=f"{title}\n{description}",
                    resolution_text=resolution.suggested_resolution if resolution is not None else None,
                    source_count=len(resolution.source_references) if resolution is not None else None,
                )
                if guardrail_result.status == GuardrailStatus.BLOCKED_RESTRICTED_CONTENT:
                    _clear_resolution(ticket)  # the resolution's own text is unsafe: never store or show it
                    _save_guardrail_block(db, ticket, guardrail_result)
                    logger.error(
                        "resolution blocked by guardrails ticket=%s reasons=%s",
                        ticket_id, guardrail_result.blocked_reasons,
                    )
                else:
                    if resolution is not None:
                        _save_resolution(db, ticket, resolution, outcome.results)
                    else:
                        _clear_resolution(ticket)  # no evidence: nothing was generated, nothing stale is kept
                    _save_guardrails_passed(db, ticket, guardrail_result)
                    # The AI's part is finished and a person must review the outcome: hand it over, so a
                    # processed ticket is not mistaken for a job that is still running. Never `resolved`.
                    change_status(db, ticket, TicketStatus.AWAITING_HUMAN)
                    logger.info(
                        "processing completed ticket=%s category=%s team=%s confidence=%.2f retrieved=%d "
                        "resolution=%s guardrail_status=%s latency_ms=%d",
                        ticket_id,
                        classification.category.value,
                        decision.assigned_team.value,
                        classification.confidence,
                        len(outcome.results),
                        "generated" if resolution is not None else "skipped_no_evidence",
                        guardrail_result.status.value,
                        latency_ms,
                    )
    db.commit()
    db.refresh(ticket)
    return ticket


def _hand_over_after_unexpected_error(db: Session, ticket: Ticket, ticket_id, cause: Exception) -> None:
    """Move a ticket out of `processing` after an error nobody planned for.

    The known failures (classification, retrieval, resolution, guardrail block) are handled
    above. Anything else (a bug, a database error while saving) used to leave the ticket in
    `processing` for good: that status cannot be entered again, so it could not be retried, and
    nothing recorded why. Here the half-done work is rolled back, the ticket is handed to a
    person, and an audit event names only the exception TYPE, because its message can echo
    ticket text or provider output. The caller re-raises the original error, so the request
    still fails visibly.

    If even this cannot be written (for example the database is down) it is logged and the
    original error remains the one that propagates; the ticket then stays in `processing` and
    can be moved by hand through the status endpoint.
    """
    logger.error(
        "unexpected error while processing ticket=%s type=%s", ticket_id, type(cause).__name__, exc_info=cause
    )
    try:
        db.rollback()
        db.refresh(ticket, with_for_update=True)
        if ticket.status != TicketStatus.PROCESSING:
            db.rollback()  # someone else already moved it: leave their change alone
            return
        record_event(
            db,
            ticket_id,
            AuditEventType.PROCESSING_FAILED,
            "Processing failed unexpectedly",
            {"error_type": "unexpected_error", "exception": type(cause).__name__},
        )
        change_status(db, ticket, TicketStatus.AWAITING_HUMAN)
        db.commit()
    except Exception:
        logger.critical(
            "could not hand ticket=%s to a person after an unexpected error; it stays in processing",
            ticket_id,
            exc_info=True,
        )
        with contextlib.suppress(Exception):
            db.rollback()


def _log_failure(ticket_id, failure: Failure, latency_ms: int) -> None:
    logger.error(
        "processing failed ticket=%s step=%s kind=%s detail=%s latency_ms=%d",
        ticket_id,
        failure.event_type.value,
        failure.kind,
        failure.detail,
        latency_ms,
        # Provider errors carry a useful traceback. Validation errors can echo model
        # output, so they are logged without one.
        exc_info=failure.cause if failure.kind != "validation_error" else False,
    )


def _save_result(
    db: Session, ticket: Ticket, result: TicketClassification, decision: RoutingDecision
) -> None:
    ticket.category = result.category.value
    ticket.priority = result.priority.value
    ticket.urgency = result.urgency.value
    ticket.impact = result.impact.value
    ticket.classification_confidence = result.confidence
    ticket.classification_reason = result.reason
    record_event(
        db,
        ticket.id,
        AuditEventType.CLASSIFICATION_COMPLETED,
        f"Ticket classified as {result.category.value} ({result.priority.value})",
        result.model_dump(mode="json"),
    )

    ticket.assigned_team = decision.assigned_team.value
    record_event(
        db,
        ticket.id,
        AuditEventType.ROUTING_DECIDED,
        decision.reason,
        {
            "category": result.category.value,
            "assigned_team": decision.assigned_team.value,
            "rule": decision.rule,
            "reason": decision.reason,
        },
    )


def _save_retrieval(db: Session, ticket: Ticket, category: str, outcome: RetrievalOutcome) -> None:
    """Store references to the retrieved chunks (ids and scores, not their text) and audit it."""
    ticket.retrieved_documents = [r.reference() for r in outcome.results]  # [] = searched, nothing relevant
    titles = list(dict.fromkeys(r.document_title for r in outcome.results))  # unique, best first
    count = len(outcome.results)
    record_event(
        db,
        ticket.id,
        AuditEventType.KNOWLEDGE_RETRIEVED,
        f"Retrieved {count} knowledge chunk(s)" if count else "No sufficiently relevant knowledge found",
        {
            "result_count": count,
            "top_score": max((r.similarity_score for r in outcome.results), default=None),
            "category": category,
            "min_score": outcome.min_score,
            "candidates_considered": outcome.candidates_considered,
            "documents": titles,
        },
    )


def _save_resolution(db: Session, ticket: Ticket, resolution: TicketResolution, evidence: list) -> None:
    """Store the suggested resolution and only the sources it actually cited, and audit it.

    This never changes `status`: a suggestion is not proof the ticket is fixed, so the
    ticket stays in `processing` for a person to review.
    """
    ticket.suggested_resolution = resolution.suggested_resolution
    ticket.resolution_confidence = resolution.resolution_confidence
    cited_ids = {str(ref.chunk_id) for ref in resolution.source_references}
    cited = [chunk for chunk in evidence if str(chunk.chunk_id) in cited_ids]
    ticket.resolution_sources = [
        {
            "document_id": str(chunk.document_id),
            "document_title": chunk.document_title,
            "chunk_id": str(chunk.chunk_id),
            "chunk_index": chunk.chunk_index,
        }
        for chunk in cited
    ]
    record_event(
        db,
        ticket.id,
        AuditEventType.RESOLUTION_GENERATED,
        f"Resolution suggested, citing {len(cited)} source(s)"
        if cited
        else "Resolution suggested: evidence was insufficient",
        {
            "result_count": len(evidence),
            "resolution_confidence": resolution.resolution_confidence,
            "source_count": len(cited),
            "reason": resolution.reason,
        },
    )


def _guardrail_details(result: GuardrailResult) -> dict:
    return {
        "status": result.status.value,
        "security_category": result.security_category,
        "grounded": result.grounded,
        "prompt_injection_suspected": result.prompt_injection_suspected,
    }


def _save_guardrails_passed(db: Session, ticket: Ticket, result: GuardrailResult) -> None:
    """Record the guardrail outcome for a resolution that was kept (or correctly not generated).

    Does not change status itself: none of these outcomes (passed, ungrounded, or a security ticket
    needing human review) is a failure. The caller then hands the ticket to a person.
    """
    ticket.guardrail_status = result.status.value
    record_event(
        db,
        ticket.id,
        AuditEventType.GUARDRAILS_CHECKED,
        f"Guardrails: {result.status.value}",
        _guardrail_details(result),
    )


def _save_guardrail_block(db: Session, ticket: Ticket, result: GuardrailResult) -> None:
    """A resolution was generated but its text failed the safety check, so it is discarded.

    Only one audit event is written (guardrails_checked, with the block reasons in its
    details) rather than a second generic failure event: the guardrail check itself is
    already the complete, specific explanation of what happened and why.
    """
    ticket.guardrail_status = result.status.value
    record_event(
        db,
        ticket.id,
        AuditEventType.GUARDRAILS_CHECKED,
        "Guardrails blocked the generated resolution",
        {**_guardrail_details(result), "blocked_reasons": result.blocked_reasons},
    )
    change_status(db, ticket, TicketStatus.AWAITING_HUMAN)


def _clear_resolution(ticket: Ticket) -> None:
    ticket.suggested_resolution = None
    ticket.resolution_confidence = None
    ticket.resolution_sources = None
    # guardrail_status describes the resolution outcome, so it is cleared here too. The two
    # callers that then generate a fresh guardrail result (the passed and blocked paths)
    # immediately set it again; only the resolution/retrieval FAILURE paths leave it cleared.
    ticket.guardrail_status = None


def _clear_retrieval_and_resolution(ticket: Ticket) -> None:
    ticket.retrieved_documents = None  # never leave evidence from an earlier run next to a new classification
    _clear_resolution(ticket)


def _save_failure(db: Session, ticket: Ticket, failure: Failure) -> None:
    record_event(
        db,
        ticket.id,
        failure.event_type,
        failure.message,
        {"error_type": failure.kind, **failure.detail},
    )
    change_status(db, ticket, TicketStatus.AWAITING_HUMAN)
