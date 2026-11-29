"""``processing_jobs`` table (design 8.3). Schema is created by migration 0003, never by create_all.
The partial unique index ``ux_jobs_active`` is created by explicit SQL in the migration and is
declared here (with ``sqlite_where``) so the model and the migration stay comparable.
"""
from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base, UTCDateTime
JOB_TYPES = ("pipeline",)
START_STAGES = ("preprocessing", "ocr", "indexing", "classification", "extraction", "validation")
JOB_STATUSES = ("queued", "running", "succeeded", "failed")
ACTIVE_JOB_STATUSES = ("queued", "running")
def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_processing_jobs_document_id"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(String, nullable=False, default="pipeline", server_default="pipeline")
    start_stage: Mapped[str] = mapped_column(String, nullable=False)
    current_stage: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="queued", server_default="queued")
    stage_progress: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    __table_args__ = (
        CheckConstraint(_in("job_type", JOB_TYPES), name="ck_processing_jobs_job_type"),
        CheckConstraint(_in("start_stage", START_STAGES), name="ck_processing_jobs_start_stage"),
        CheckConstraint(_in("status", JOB_STATUSES), name="ck_processing_jobs_status"),
        CheckConstraint("attempt >= 0", name="ck_processing_jobs_attempt"),
        Index("ix_processing_jobs_document_id", "document_id", "created_at"),
        Index("ix_processing_jobs_status", "status"),
        Index(
            "ux_jobs_active",
            "document_id",
            unique=True,
            sqlite_where=text("status IN ('queued','running')"),
        ),
    )
