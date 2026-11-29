"""``validation_results`` table (design 8.2). Schema is created by migration 0005, never by create_all.

A validation run replaces the document's rows, so the table holds the latest run only.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, UTCDateTime

VALIDATION_RESULTS = ("pass", "fail")
DETAILS_MAX_LENGTH = 1000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ValidationResult(Base):
    __tablename__ = "validation_results"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_validation_results_document_id"), nullable=False
    )
    validation_rule: Mapped[str] = mapped_column(String, nullable=False)
    result: Mapped[str] = mapped_column(String, nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint("result IN ('pass', 'fail')", name="ck_validation_results_result"),
        CheckConstraint("length(details) <= 1000", name="ck_validation_results_details_length"),
        Index("ix_validation_results_document_id_validation_rule", "document_id", "validation_rule"),
    )