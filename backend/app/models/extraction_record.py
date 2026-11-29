"""``extraction_records`` table (design 8.2). Schema is created by migration 0005, never by create_all.

Many rows per document (one per extraction attempt). Rows are never updated. ``extracted_json`` is
the lenient parsed object as returned (NULL when the output was not a JSON object; ``raw_output``
is kept then).
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, UTCDateTime

EXTRACTION_STATUSES = ("succeeded", "invalid", "failed")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ExtractionRecord(Base):
    __tablename__ = "extraction_records"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_extraction_records_document_id"), nullable=False
    )
    document_type: Mapped[str] = mapped_column(String, nullable=False)
    # SQL NULL (not JSON 'null') when absent.
    extracted_json: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    raw_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_model: Mapped[str] = mapped_column(String, nullable=False)
    extraction_status: Mapped[str] = mapped_column(String, nullable=False)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    field_confidence: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint(
            "extraction_status IN ('succeeded', 'invalid', 'failed')", name="ck_extraction_records_extraction_status"
        ),
        Index("ix_extraction_records_document_id_created_at", "document_id", "created_at"),
    )