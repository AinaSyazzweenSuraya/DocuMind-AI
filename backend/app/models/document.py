"""``documents`` table (design 8.2, 8.3). Schema is created by migration 0002, never by create_all.

``status`` is written only by StatusTransitionService (later task); the column default is PENDING.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, UTCDateTime

STATUSES = ("PENDING", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED")
DOCUMENT_TYPES = ("invoice", "receipt", "contract", "unclassified")
FAILED_STAGES = ("preprocessing", "ocr", "indexing", "classification", "extraction", "validation")
REVIEW_REASONS = ("low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed")
INDEX_STATUSES = ("not_indexed", "indexed", "failed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    original_filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(String, nullable=False)  # relative to DATA_DIR
    file_hash: Mapped[str] = mapped_column(String, nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="PENDING", server_default="PENDING")
    document_type: Mapped[str | None] = mapped_column(String, nullable=True)
    classification_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    failed_stage: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    escalated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    index_status: Mapped[str] = mapped_column(
        String, nullable=False, default="not_indexed", server_default="not_indexed"
    )
    uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint("file_size > 0", name="ck_documents_file_size_positive"),
        CheckConstraint(_in("status", STATUSES), name="ck_documents_status"),
        CheckConstraint(
            "document_type IS NULL OR " + _in("document_type", DOCUMENT_TYPES), name="ck_documents_document_type"
        ),
        CheckConstraint(
            "classification_confidence IS NULL OR classification_confidence BETWEEN 0 AND 1",
            name="ck_documents_classification_confidence",
        ),
        CheckConstraint(
            "failed_stage IS NULL OR " + _in("failed_stage", FAILED_STAGES), name="ck_documents_failed_stage"
        ),
        CheckConstraint(
            "review_reason IS NULL OR " + _in("review_reason", REVIEW_REASONS), name="ck_documents_review_reason"
        ),
        CheckConstraint("escalated IN (0, 1)", name="ck_documents_escalated"),
        CheckConstraint(_in("index_status", INDEX_STATUSES), name="ck_documents_index_status"),
        CheckConstraint(
            "status <> 'FAILED' OR (failed_stage IS NOT NULL AND last_error IS NOT NULL AND review_reason IS NULL)",
            name="ck_documents_failed_consistency",
        ),
        CheckConstraint(
            "status <> 'NEEDS_REVIEW' OR (review_reason IS NOT NULL AND failed_stage IS NULL AND last_error IS NULL)",
            name="ck_documents_needs_review_consistency",
        ),
        Index("ux_documents_file_hash", "file_hash", unique=True),
        Index("ix_documents_status", "status"),
        Index("ix_documents_uploaded_at", "uploaded_at"),
    )
