"""Data access for ``audit_log`` (design 8.3). Callers own commit/rollback so the row is
written in the same transaction as the status change."""
from __future__ import annotations
import uuid
from datetime import datetime, timezone
from sqlalchemy import literal_column, select
from sqlalchemy.orm import Session
from app.models.audit_log import AuditLog
def add(
    session: Session,
    document_id: str,
    *,
    previous_state: str,
    new_state: str,
    actor: str,
    reason: str,
    job_id: str | None = None,
    review_reason: str | None = None,
    failed_stage: str | None = None,
    details: dict | None = None,
    created_at: datetime | None = None,
) -> AuditLog:
    row = AuditLog(
        id=str(uuid.uuid4()),
        document_id=document_id,
        job_id=job_id,
        previous_state=previous_state,
        new_state=new_state,
        actor=actor,
        reason=reason,
        review_reason=review_reason,
        failed_stage=failed_stage,
        details=details,
        created_at=created_at or datetime.now(timezone.utc),
    )
    session.add(row)
    session.flush()
    return row
def list_for_document(session: Session, document_id: str) -> list[AuditLog]:
    """Oldest first (``created_at``, then insertion order)."""
    stmt = (
        select(AuditLog)
        .where(AuditLog.document_id == document_id)
        .order_by(AuditLog.created_at, literal_column("rowid"))
    )
    return list(session.scalars(stmt))
