"""Document status enum, Transition_Table and the single status writer (design 7.3, Req 14.10, 14.14).

``StatusTransitionService`` is the only writer of ``documents.status``.
"""
from __future__ import annotations

from enum import Enum
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.core.logging import log_event
from app.models.document import REVIEW_REASONS, STATUSES, Document, _utcnow
from app.repositories import audit_log_repo


class Status(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    APPROVED = "APPROVED"


assert tuple(s.value for s in Status) == STATUSES, "Status enum must match the documents status CHECK values"

TRANSITIONS: dict[Status, frozenset[Status]] = {
    Status.PENDING: frozenset({Status.PROCESSING}),
    Status.PROCESSING: frozenset({Status.COMPLETED, Status.FAILED, Status.NEEDS_REVIEW}),
    Status.NEEDS_REVIEW: frozenset({Status.APPROVED, Status.PROCESSING, Status.FAILED}),
    Status.FAILED: frozenset({Status.PROCESSING}),
    Status.COMPLETED: frozenset({Status.PROCESSING, Status.NEEDS_REVIEW}),
    Status.APPROVED: frozenset({Status.PROCESSING}),
}


def can_transition(current: Status | str, target: Status | str) -> bool:
    """True when ``current -> target`` is an edge of the Transition_Table. Unknown values are rejected."""
    try:
        cur, tgt = Status(current), Status(target)
    except ValueError:
        return False
    return tgt in TRANSITIONS[cur]


class InvalidTransitionError(ConflictError):
    """The requested status change is not permitted, or lost a race (HTTP 409)."""

    def __init__(self, document_id: str, current: str, target: str) -> None:
        super().__init__(f"Cannot change status from {current} to {target}: the document status is {current}.")
        self.document_id = document_id
        self.current = current
        self.target = target


def _side_effects(
    target: Status,
    failed_stage: str | None,
    last_error: str | None,
    review_reason: str | None,
    escalated: bool | None,
) -> dict[str, Any]:
    """Column values written together with the new status (design 7.3 ``side_effects``)."""
    if target is Status.PROCESSING:
        return {"failed_stage": None, "last_error": None, "review_reason": None, "escalated": 0}
    if target is Status.FAILED:
        values: dict[str, Any] = {"failed_stage": failed_stage, "last_error": last_error, "review_reason": None}
    elif target is Status.NEEDS_REVIEW:
        return {"review_reason": review_reason, "escalated": 1, "failed_stage": None, "last_error": None}
    elif target is Status.COMPLETED:
        values = {"failed_stage": None, "last_error": None, "review_reason": None}
    elif target is Status.APPROVED:
        return {"failed_stage": None, "last_error": None}  # review_reason and escalated retained
    else:
        values = {}
    if escalated is not None:
        values["escalated"] = 1 if escalated else 0
    return values


class StatusTransitionService:
    def transition(
        self,
        session: Session,
        document_id: str,
        target: Status | str,
        *,
        actor: str,
        reason: str | None = None,
        job_id: str | None = None,
        failed_stage: str | None = None,
        last_error: str | None = None,
        review_reason: str | None = None,
        escalated: bool | None = None,
        details: dict | None = None,
    ) -> Document:
        """Validate, update (compare-and-set), audit, in the caller's transaction.

        Raises ``InvalidTransitionError`` (409) for a rejected change or a lost race,
        ``ValueError`` for missing FAILED / NEEDS_REVIEW data, ``NotFoundError`` for an unknown id.
        """
        target = Status(target)
        row = session.execute(
            Document.__table__.select().where(Document.id == document_id)
        ).mappings().first()
        if row is None:
            raise NotFoundError("The requested resource was not found.")
        current = row["status"]

        if not can_transition(current, target):
            log_event(
                "status.transition_rejected", level="error",
                document_id=document_id, current=current, target=target.value,
            )
            raise InvalidTransitionError(document_id, current, target.value)
        if target is Status.FAILED and not (failed_stage and last_error):
            raise ValueError("FAILED requires failed_stage and last_error")
        if target is Status.NEEDS_REVIEW and review_reason not in REVIEW_REASONS:
            raise ValueError("NEEDS_REVIEW requires a review_reason from the permitted values")

        cleared: dict[str, Any] = {}
        if target is Status.PROCESSING:
            cleared = {
                k: row[k] for k in ("failed_stage", "last_error", "review_reason") if row[k]
            }
            if row["escalated"]:
                cleared["escalated"] = True

        result = session.execute(
            update(Document)
            .where(Document.id == document_id, Document.status == current)
            .values(
                status=target.value,
                updated_at=_utcnow(),
                **_side_effects(target, failed_stage, last_error, review_reason, escalated),
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            log_event(
                "status.transition_rejected", level="error",
                document_id=document_id, current=current, target=target.value, cause="lost_race",
            )
            raise InvalidTransitionError(document_id, current, target.value)

        audit_log_repo.add(
            session,
            document_id,
            previous_state=current,
            new_state=target.value,
            actor=actor,
            reason=reason or "",
            job_id=job_id,
            review_reason=review_reason if target is Status.NEEDS_REVIEW else None,
            failed_stage=failed_stage if target is Status.FAILED else None,
            details={**(details or {}), **({"cleared": cleared} if cleared else {})} or None,
        )
        doc = session.get(Document, document_id)
        if doc is not None:
            session.refresh(doc)
        return doc
