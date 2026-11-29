"""Data access for ``ocr_results`` (design 8.2, 4.5, 4.6). Callers own commit/rollback.

Bounding boxes are large, so reads defer that column unless ``include_boxes=True``. On a
deferred row, touching ``bounding_boxes`` triggers a lazy load while the session is open
and raises once it is detached.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, defer

from app.models.ocr_result import OcrResult


def upsert_page(
    session: Session,
    *,
    document_id: str,
    page_number: int,
    ocr_engine: str,
    status: str,
    extracted_text: str = "",
    processing_time_ms: int | None = None,
    bounding_boxes: list | None = None,
    error_details: str | None = None,
) -> OcrResult:
    """Insert the page row, or replace every field of the existing row (id is kept)."""
    row = session.scalars(
        select(OcrResult)
        .where(OcrResult.document_id == document_id, OcrResult.page_number == page_number)
        .execution_options(populate_existing=True)
    ).first()
    if row is None:
        row = OcrResult(id=str(uuid.uuid4()), document_id=document_id, page_number=page_number)
        session.add(row)
    row.ocr_engine = ocr_engine
    row.status = status
    row.extracted_text = extracted_text
    row.processing_time_ms = processing_time_ms
    row.bounding_boxes = bounding_boxes
    row.error_details = error_details
    row.created_at = datetime.now(timezone.utc)
    session.flush()
    return row


def list_by_document(session: Session, document_id: str, *, include_boxes: bool = False) -> list[OcrResult]:
    """Rows ordered by page number; ``bounding_boxes`` is deferred unless ``include_boxes``."""
    stmt = select(OcrResult).where(OcrResult.document_id == document_id).order_by(OcrResult.page_number)
    if not include_boxes:
        stmt = stmt.options(defer(OcrResult.bounding_boxes))
    return list(session.scalars(stmt.execution_options(populate_existing=True)))


def delete_by_document(session: Session, document_id: str) -> int:
    """Delete every row of the document; returns the number removed."""
    res = session.execute(delete(OcrResult).where(OcrResult.document_id == document_id))
    session.expire_all()
    return res.rowcount or 0
