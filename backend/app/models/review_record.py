"""``review_records`` table (design 8.2). Schema is created by migration 0006, never by create_all.
Many rows per document (history). ``corrected_json`` is NULL for an approval without edits.
"""
from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base, UTCDateTime
REVIEWER_STATUSES = ("approved", "corrected")
OVERRIDE_TYPES = ("invoice", "receipt", "contract")
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
class ReviewRecord(Base):
    __tablename__ = "review_records"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_review_records_document_id"), nullable=False
    )
    reviewer_status: Mapped[str] = mapped_column(String, nullable=False)
    # SQL NULL (not JSON 'null') when absent.
    corrected_json: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    document_type_override: Mapped[str | None] = mapped_column(String, nullable=True)
    # [{rule, reason}]
    acknowledgements: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(String, nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
    __table_args__ = (
        CheckConstraint("reviewer_status IN ('approved', 'corrected')", name="ck_review_records_reviewer_status"),
        CheckConstraint(
            "document_type_override IN ('invoice', 'receipt', 'contract')", name="ck_review_records_document_type_override"
        ),
        Index("ix_review_records_document_id", "document_id"),
    )