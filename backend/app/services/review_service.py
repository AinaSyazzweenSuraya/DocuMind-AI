"""Review submission validation phase (task 32.2, design 7.4; Req 8.4, 8.5, 8.6, 8.7, 8.11, 8.13, 8.14).

``validate_submission`` is read-only: it never writes rows or changes status. Order of checks:
404 unknown document -> 409 when not NEEDS_REVIEW (before any body validation) -> reviewer_status ->
document_type override -> effective JSON -> Strict schema -> Validator re-run -> acknowledgements.
Persistence and the approval decision belong to task 32.3.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.logging import log_event
from app.repositories import (
    documents_repo,
    extraction_records_repo,
    review_records_repo,
    validation_results_repo,
)
from app.schemas.extraction import schema_for
from app.schemas.review import NON_DATA_RULES, ReviewSubmission
from app.services.ai.validate import ValidationRuleResult, Validator
from app.services.status_service import Status, StatusTransitionService

OVERRIDE_TYPES = ("invoice", "receipt", "contract")
REVIEWER_STATUSES = ("approved", "corrected")


@dataclass(frozen=True)
class ValidatedReview:
    """Outcome of a successful validation phase, consumed by the persistence phase (32.3)."""

    document_id: str
    reviewer_status: str
    effective_type: str
    override_type: str | None
    effective_json: dict[str, Any]
    corrected_json: dict[str, Any] | None
    results: list[ValidationRuleResult]
    acknowledgements: list[dict[str, str]] = field(default_factory=list)

    @property
    def failing_rules(self) -> list[str]:
        return [r.rule_name for r in self.results if not r.passed]


@dataclass(frozen=True)
class ReviewOutcome:
    """Result of ``submit_review`` (task 32.3)."""

    document_id: str
    status: str
    review_record_id: str
    document_type: str
    remaining_failures: list[ValidationRuleResult]


def submit_review(
    session: Session,
    document_id: str,
    body: ReviewSubmission,
    validator: Validator,
    status_service: StatusTransitionService,
    *,
    vector_store: Any | None = None,
    actor: str = "reviewer",
) -> ReviewOutcome:
    """Validate, persist the review in one transaction, then decide APPROVED or stay NEEDS_REVIEW.

    ``extraction_records`` is never written (Req 8.10). Approval needs every failing rule to be an
    acknowledged non-data rule; the status change goes through ``StatusTransitionService`` after commit.
    """
    v = validate_submission(session, document_id, body, validator)
    try:
        record = review_records_repo.create(
            session,
            document_id=document_id,
            reviewer_status=v.reviewer_status,
            corrected_json=v.corrected_json,
            document_type_override=v.override_type,
            acknowledgements=v.acknowledgements,
        )
        validation_results_repo.replace_for_document(
            session,
            document_id,
            [
                {"validation_rule": r.rule_name, "result": "pass" if r.passed else "fail", "details": r.details or ""}
                for r in v.results
            ],
        )
        if v.override_type is not None:
            documents_repo.set_classification(session, document_id, v.override_type, None)
        record_id = record.id
        session.commit()
    except Exception:
        session.rollback()
        raise

    acknowledged = {a["rule"] for a in v.acknowledgements if a["rule"] in NON_DATA_RULES}
    remaining = [r for r in v.results if not r.passed and r.rule_name not in acknowledged]

    if v.override_type is not None and vector_store is not None:
        try:
            vector_store.set_document_type(document_id, v.override_type)
        except Exception as exc:  # best effort; nothing is re-indexed
            log_event("review.vector_store_type_update_failed", level="warning",
                      document_id=document_id, error=str(exc))

    status = Status.NEEDS_REVIEW.value
    if not remaining:
        status_service.transition(
            session, document_id, Status.APPROVED, actor=actor,
            reason=f"review {v.reviewer_status}",
        )
        session.commit()
        status = Status.APPROVED.value
    return ReviewOutcome(document_id, status, record_id, v.effective_type, remaining)


def _field_path(loc: tuple[Any, ...], prefix: str) -> str:
    parts = [str(p) for p in loc]
    return ".".join([prefix, *parts]) if parts else prefix


def strict_field_errors(document_type: str, data: dict[str, Any], prefix: str = "corrected_json") -> dict[str, str]:
    """Validate ``data`` against the Strict schema; map each failing field to its reason(s)."""
    try:
        schema_for(document_type).model_validate(data)
    except ValidationError as exc:
        errors: dict[str, list[str]] = {}
        for err in exc.errors():
            errors.setdefault(_field_path(err["loc"], prefix), []).append(err["msg"])
        return {k: "; ".join(v) for k, v in errors.items()}
    return {}


def validate_submission(
    session: Session, document_id: str, body: ReviewSubmission, validator: Validator
) -> ValidatedReview:
    doc = documents_repo.get(session, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    session.refresh(doc)
    if doc.status != Status.NEEDS_REVIEW.value:
        raise ConflictError(
            f"Cannot review: the document status is {doc.status}, only NEEDS_REVIEW documents can be reviewed."
        )

    if body.reviewer_status not in REVIEWER_STATUSES:
        raise ValidationAppError(fields={"reviewer_status": "must be 'approved' or 'corrected'"})

    current_type = doc.document_type
    unclassified = current_type in (None, "unclassified")
    override = body.document_type
    if override is not None:
        if not unclassified:
            raise ValidationAppError(
                fields={"document_type": "can only be set when the document type is unclassified"}
            )
        if override not in OVERRIDE_TYPES:
            raise ValidationAppError(fields={"document_type": "must be one of invoice, receipt, contract"})
    elif unclassified:
        raise ValidationAppError(
            fields={"document_type": "required: the document is unclassified, choose invoice, receipt or contract"}
        )
    effective_type = override or current_type

    corrected = body.corrected_json
    if corrected is not None:
        effective_json, prefix = corrected, "corrected_json"
    elif unclassified:
        raise ValidationAppError(fields={"corrected_json": "required for an unclassified document"})
    else:
        record = extraction_records_repo.latest(session, document_id)
        effective_json = record.extracted_json if record is not None else None
        prefix = "extracted_json"
        if not isinstance(effective_json, dict):
            raise ValidationAppError(
                fields={"corrected_json": "required: the document has no extracted data to approve"}
            )

    field_errors = strict_field_errors(effective_type, effective_json, prefix)
    if field_errors:
        raise ValidationAppError(fields=field_errors)

    results = validator.validate(document_id, effective_type, effective_json)
    failing = {r.rule_name for r in results if not r.passed}

    ack_errors: dict[str, str] = {}
    acks: list[dict[str, str]] = []
    for i, ack in enumerate(body.acknowledgements):
        key = f"acknowledgements[{i}]"
        if not ack.reason.strip():
            ack_errors[f"{key}.reason"] = "a reason is required"
        if ack.rule not in NON_DATA_RULES:
            ack_errors[f"{key}.rule"] = f"rule {ack.rule!r} cannot be acknowledged: only non-data rules can"
        elif ack.rule not in failing:
            ack_errors[f"{key}.rule"] = f"rule {ack.rule!r} is not failing, nothing to acknowledge"
        acks.append({"rule": ack.rule, "reason": ack.reason})
    if ack_errors:
        raise ValidationAppError(fields=ack_errors)

    return ValidatedReview(
        document_id=document_id,
        reviewer_status=body.reviewer_status,
        effective_type=effective_type,
        override_type=override,
        effective_json=effective_json,
        corrected_json=corrected,
        results=results,
        acknowledgements=acks,
    )
