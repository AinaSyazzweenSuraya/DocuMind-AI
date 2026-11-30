"""Data access for ``extraction_records`` (design 8.2, 6.5). Callers own commit/rollback.

Rows are history: they are inserted and never updated.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, event, inspect, select, text
from sqlalchemy.orm import Session

from app.models.extraction_record import ExtractionRecord


_IMMUTABLE = ("extracted_json", "raw_output")


@event.listens_for(ExtractionRecord, "before_update")
def _reject_output_update(mapper, connection, target) -> None:  # noqa: ANN001
    """The stored model output is history: refuse any change to it after creation."""
    state = inspect(target)
    for name in _IMMUTABLE:
        if state.attrs[name].history.has_changes():
            raise ValueError(f"extraction_records.{name} is immutable after creation")


def create(
    session: Session,
    *,
    document_id: str,
    document_type: str,
    extraction_model: str,
    extraction_status: str,
    extracted_json: dict | None = None,
    raw_output: str | None = None,
    error_details: str | None = None,
    field_confidence: dict | None = None,
    created_at: datetime | None = None,
) -> ExtractionRecord:
    row = ExtractionRecord(
        id=str(uuid.uuid4()),
        document_id=document_id,
        document_type=document_type,
        extracted_json=extracted_json,
        raw_output=raw_output,
        extraction_model=extraction_model,
        extraction_status=extraction_status,
        error_details=error_details,
        field_confidence=field_confidence,
        created_at=created_at or datetime.now(timezone.utc),
    )
    session.add(row)
    session.flush()
    return row


def latest(session: Session, document_id: str) -> ExtractionRecord | None:
    """Current extraction: newest ``created_at``, ties broken by the later ``rowid``."""
    return session.scalars(
        select(ExtractionRecord)
        .where(ExtractionRecord.document_id == document_id)
        .order_by(ExtractionRecord.created_at.desc(), text("extraction_records.rowid DESC"))
        .limit(1)
    ).first()


def list_by_document(session: Session, document_id: str) -> list[ExtractionRecord]:
    """All attempts, oldest first (same ordering key as ``latest``)."""
    return list(
        session.scalars(
            select(ExtractionRecord)
            .where(ExtractionRecord.document_id == document_id)
            .order_by(ExtractionRecord.created_at, text("extraction_records.rowid"))
        )
    )


def delete_by_document(session: Session, document_id: str) -> int:
    """Delete every row of the document; returns the number removed."""
    res = session.execute(delete(ExtractionRecord).where(ExtractionRecord.document_id == document_id))
    session.expire_all()
    return res.rowcount or 0