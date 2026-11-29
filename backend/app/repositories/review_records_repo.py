"""Data access for ``review_records`` (design 8.2, 7.4). Callers own commit/rollback.
Rows are history: they are inserted and never updated.
"""
from __future__ import annotations
import uuid
from datetime import datetime, timezone
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.models.review_record import ReviewRecord
def create(
    session: Session,
    *,
    document_id: str,
    reviewer_status: str,
    corrected_json: dict | None = None,
    document_type_override: str | None = None,
    acknowledgements: list | None = None,
    reviewer_id: str | None = None,
    reviewed_at: datetime | None = None,
) -> ReviewRecord:
    row = ReviewRecord(
        id=str(uuid.uuid4()),
        document_id=document_id,
        reviewer_status=reviewer_status,
        corrected_json=corrected_json,
        document_type_override=document_type_override,
        acknowledgements=acknowledgements,
        reviewer_id=reviewer_id,
        reviewed_at=reviewed_at or datetime.now(timezone.utc),
    )
    session.add(row)
    session.flush()
    return row
def latest(session: Session, document_id: str) -> ReviewRecord | None:
    """Current review: newest ``reviewed_at``, ties broken by the later ``rowid``."""
    return session.scalars(
        select(ReviewRecord)
        .where(ReviewRecord.document_id == document_id)
        .order_by(ReviewRecord.reviewed_at.desc(), text("review_records.rowid DESC"))
        .limit(1)
    ).first()