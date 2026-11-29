"""Job service (task 16.1, design 3.5): thin, validated layer over ``jobs_repo``.

Callers own commit/rollback.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models.processing_job import ProcessingJob
from app.repositories import jobs_repo

STAGES = ("preprocessing", "ocr", "classification", "extraction", "validation", "indexing")
DECIDE = "decide"
# Pipeline order of design 3.5 (indexing runs before classification), then the decision step.
PIPELINE_ORDER = ("preprocessing", "ocr", "indexing", "classification", "extraction", "validation")


def resume_plan(start_stage: str) -> list[str]:
    """Stages from ``start_stage`` onward in pipeline order, ending with the decision step."""
    if start_stage not in PIPELINE_ORDER:
        raise ValueError(f"unknown start_stage: {start_stage!r}")
    return [*PIPELINE_ORDER[PIPELINE_ORDER.index(start_stage):], DECIDE]


STAGE_STATUSES = ("pending", "running", "succeeded", "failed", "skipped")


def new_stage_progress(**overrides) -> dict:
    """Progress entry for one stage: ``{status, attempts, started_at, finished_at, error, pages_done, pages_total}``."""
    entry = {
        "status": "pending", "attempts": 0, "started_at": None, "finished_at": None,
        "error": None, "pages_done": None, "pages_total": None,
    }
    unknown = set(overrides) - set(entry)
    if unknown:
        raise ValueError(f"unknown stage progress fields: {sorted(unknown)}")
    entry.update(overrides)
    return entry


def create_and_enqueue(session: Session, document_id: str, start_stage: str) -> ProcessingJob:
    """Insert a ``queued`` job. A second active job for the document raises ``ConflictError``."""
    if start_stage not in STAGES:
        raise ValueError(f"unknown start_stage: {start_stage!r}")
    try:
        with session.begin_nested():
            return jobs_repo.create(session, document_id=document_id, start_stage=start_stage)
    except IntegrityError as exc:
        if "processing_jobs.document_id" in str(exc.orig) or "ux_jobs_active" in str(exc.orig):
            raise ConflictError("The document already has an active processing job.") from exc
        raise


def get(session: Session, job_id: str) -> ProcessingJob:
    job = jobs_repo.get(session, job_id)
    if job is None:
        raise NotFoundError("The job was not found.")
    return job


def list_for_document(session: Session, document_id: str) -> list[ProcessingJob]:
    """Newest first."""
    return jobs_repo.list_by_document(session, document_id)


def update_stage_progress(
    session: Session, job_id: str, stage: str, *, current_stage: str | None = None, **fields
) -> ProcessingJob | None:
    """Merge ``fields`` into the progress entry of ``stage`` (created if missing) and refresh the heartbeat."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage!r}")
    job = jobs_repo.get(session, job_id)
    if job is None:
        return None
    progress = {k: dict(v) for k, v in (job.stage_progress or {}).items()}
    entry = progress.get(stage) or new_stage_progress()
    merged = new_stage_progress(**{**entry, **fields})
    progress[stage] = merged
    return jobs_repo.update_progress(
        session, job_id, stage_progress=progress, current_stage=current_stage or stage
    )


def update_progress(session: Session, job_id: str, **fields) -> ProcessingJob | None:
    """Pass-through for status, attempt, timestamps and error details; always refreshes the heartbeat."""
    return jobs_repo.update_progress(session, job_id, **fields)


def heartbeat(session: Session, job_id: str, now: datetime | None = None) -> ProcessingJob | None:
    return jobs_repo.touch_heartbeat(session, job_id, now)


def queued_count(session: Session) -> int:
    """Number of queued jobs (feeds the queue gate of task 15.1)."""
    return jobs_repo.count_queued(session)
