"""``ocr_results`` table (design 8.2). Schema is created by migration 0004, never by create_all.

One row per (document, page). ``page_number`` has no upper bound: ``MAX_PDF_PAGES`` is enforced at upload.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, UTCDateTime

OCR_STATUSES = ("completed", "failed")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OcrResult(Base):
    __tablename__ = "ocr_results"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_ocr_results_document_id"), nullable=False
    )
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ocr_engine: Mapped[str] = mapped_column(String, nullable=False)
    processing_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # [{box: [[x,y]*4], text, confidence}]; SQL NULL (not JSON 'null') when absent.
    bounding_boxes: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint("page_number >= 1", name="ck_ocr_results_page_number"),
        CheckConstraint("status IN ('completed', 'failed')", name="ck_ocr_results_status"),
        UniqueConstraint("document_id", "page_number", name="uq_ocr_results_document_page"),
        Index("ix_ocr_results_document_id", "document_id"),
    )
