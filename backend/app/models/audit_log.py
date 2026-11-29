"""``audit_log`` table (design 8.3). Schema is created by migration 0003, never by create_all.
Rows are written by StatusTransitionService (later task) through ``audit_log_repo``.
"""
from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import JSON, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base, UTCDateTime
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_audit_log_document_id"), nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(String, nullable=True)
    previous_state: Mapped[str] = mapped_column(String, nullable=False)
    new_state: Mapped[str] = mapped_column(String, nullable=False)
    actor: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    review_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    failed_stage: Mapped[str | None] = mapped_column(String, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
    __table_args__ = (Index("ix_audit_log_document_id", "document_id", "created_at"),)
