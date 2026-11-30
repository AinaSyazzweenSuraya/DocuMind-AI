"""Validation service: input selection, rule run, result replacement, escalation (Req 7.1, 7.2, 7.10, 7.11).

The Validator never writes ``documents.status``; only ``StatusTransitionService`` does. The caller owns
the transaction (commit/rollback).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from app.repositories import extraction_records_repo, ocr_results_repo, validation_results_repo
from app.services.ai.agent import DocumentState, decide_escalation
from app.services.ai.validate import ValidationRuleResult, Validator
from app.services.status_service import Status, StatusTransitionService, can_transition

NO_EXTRACTION_MESSAGE = "no extraction available"


def select_validation_input(session: Session, document_id: str) -> dict[str, Any]:
    """Latest non-null review ``corrected_json``, else latest non-null extraction ``extracted_json``.

    Ignores ``extraction_status``. Raises ``ConflictError`` ("no extraction available") when neither exists.
    """
    review = session.scalars(
        select(ReviewRecord.corrected_json)
        .where(ReviewRecord.document_id == document_id, ReviewRecord.corrected_json.is_not(None))
        .order_by(ReviewRecord.reviewed_at.desc(), text("review_records.rowid DESC"))
        .limit(1)
    ).first()
    if isinstance(review, dict):
        return review
    extracted = session.scalars(
        select(ExtractionRecord.extracted_json)
        .where(ExtractionRecord.document_id == document_id, ExtractionRecord.extracted_json.is_not(None))
        .order_by(ExtractionRecord.created_at.desc(), text("extraction_records.rowid DESC"))
        .limit(1)
    ).first()
    if isinstance(extracted, dict):
        return extracted
    raise ConflictError(NO_EXTRACTION_MESSAGE)


def _state(session: Session, doc: Document, results: list[ValidationRuleResult]) -> DocumentState:
    ocr_text = "\n".join(
        r.extracted_text or "" for r in ocr_results_repo.list_by_document(session, doc.id) if r.status == "completed"
    )
    record = extraction_records_repo.latest(session, doc.id)
    failures = tuple(r.rule_name for r in results if not r.passed)
    return DocumentState(
        document_id=doc.id,
        status=doc.status,
        document_type=doc.document_type,
        classification_confidence=doc.classification_confidence,
        ocr_text=ocr_text,
        extraction_status=record.extraction_status if record is not None else None,
        validation_failed=bool(failures),
        validation_failures=failures,
    )


def validate_document(
    session: Session,
    document_id: str,
    *,
    validator: Validator,
    status_service: StatusTransitionService,
    confidence_threshold: float,
    actor: str = "system",
    job_id: str | None = None,
) -> list[ValidationResult]:
    """Run the Validator on the selected input and replace the Document's ``validation_results``.

    When a rule fails and COMPLETED/PROCESSING -> NEEDS_REVIEW is permitted, applies ``decide_escalation``
    and transitions. Otherwise the status is left unchanged (no rejected-transition log).
    """
    doc = session.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    data = select_validation_input(session, document_id)  # 409 before any write
    results = validator.validate(document_id, doc.document_type, data)
    rows = validation_results_repo.replace_for_document(
        session,
        document_id,
        [
            {"validation_rule": r.rule_name, "result": "pass" if r.passed else "fail", "details": r.details or ""}
            for r in results
        ],
    )
    if any(not r.passed for r in results) and can_transition(doc.status, Status.NEEDS_REVIEW):
        escalate, reason = decide_escalation(_state(session, doc, results), confidence_threshold)
        if escalate:
            status_service.transition(
                session, document_id, Status.NEEDS_REVIEW, actor=actor, job_id=job_id,
                review_reason=reason, escalated=True,
            )
    return rows
