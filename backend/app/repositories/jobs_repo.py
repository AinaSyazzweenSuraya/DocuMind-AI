"""Data access for ``processing_jobs`` (design 8.3, 8.4). Callers own commit/rollback."""
from __future__ import annotations
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session
from app.models.processing_job import ProcessingJob
_UNSET = object()
def create(
    session: Session,
    *,
    document_id: str,
    start_stage: str,
    job_type: str = "pipeline",
    id: str | None = None,
) -> ProcessingJob:
    """Insert a ``queued`` job. A second active job for the document raises IntegrityError
    (partial unique index ``ux_jobs_active``)."""
    job = ProcessingJob(
        id=id or str(uuid.uuid4()),
        document_id=document_id,
        job_type=job_type,
        start_stage=start_stage,
        status="queued",
        stage_progress={},
        attempt=0,
        created_at=datetime.now(timezone.utc),
    )
    session.add(job)
    session.flush()
    return job
def get(session: Session, job_id: str) -> ProcessingJob | None:
    return session.scalars(
        select(ProcessingJob).where(ProcessingJob.id == job_id).execution_options(populate_existing=True)
    ).first()
def list_by_document(session: Session, document_id: str) -> list[ProcessingJob]:
    """Newest first (``created_at`` then ``rowid`` as tie-break)."""
    stmt = (
        select(ProcessingJob)
        .where(ProcessingJob.document_id == document_id)
        .order_by(ProcessingJob.created_at.desc(), literal_column("rowid").desc())
    )
    return list(session.scalars(stmt))
def update_progress(
    session: Session,
    job_id: str,
    *,
    status: str | object = _UNSET,
    current_stage: str | None | object = _UNSET,
    stage_progress: dict | object = _UNSET,
    attempt: int | object = _UNSET,
    error_details: str | None | object = _UNSET,
    started_at: datetime | None | object = _UNSET,
    deadline_at: datetime | None | object = _UNSET,
    finished_at: datetime | None | object = _UNSET,
    heartbeat_at: datetime | None = None,
) -> ProcessingJob | None:
    """Update the given fields and always refresh ``heartbeat_at`` (default: now)."""
    job = get(session, job_id)
    if job is None:
        return None
    for name, value in (
        ("status", status), ("current_stage", current_stage), ("stage_progress", stage_progress),
        ("attempt", attempt), ("error_details", error_details), ("started_at", started_at),
        ("deadline_at", deadline_at), ("finished_at", finished_at),
    ):
        if value is not _UNSET:
            setattr(job, name, value)
    job.heartbeat_at = heartbeat_at or datetime.now(timezone.utc)
    session.flush()
    return job
def touch_heartbeat(session: Session, job_id: str, now: datetime | None = None) -> ProcessingJob | None:
    job = get(session, job_id)
    if job is None:
        return None
    job.heartbeat_at = now or datetime.now(timezone.utc)
    session.flush()
    return job
def count_queued(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ProcessingJob).where(ProcessingJob.status == "queued")) or 0
def list_stale_running(
    session: Session, now: datetime, heartbeat_timeout: timedelta
) -> list[ProcessingJob]:
    """Running jobs whose ``deadline_at`` has passed or whose last heartbeat
    (``heartbeat_at``, else ``started_at``) is older than ``heartbeat_timeout``."""
    cutoff = now - heartbeat_timeout
    last_beat = func.coalesce(ProcessingJob.heartbeat_at, ProcessingJob.started_at)
    stmt = (
        select(ProcessingJob)
        .where(
            ProcessingJob.status == "running",
            (ProcessingJob.deadline_at < now) | (last_beat < cutoff),
        )
        .order_by(ProcessingJob.created_at, ProcessingJob.id)
        .execution_options(populate_existing=True)
    )
    return list(session.scalars(stmt))
