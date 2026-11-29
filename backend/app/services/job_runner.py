"""JobRunner: bounded worker pool and job claim (task 16.4, design 3.5).

The executor receives only the job id; a worker always re-reads state from the database and opens its own
session per unit of work (Req 23.2). Stage execution (task 16.7) plugs in through ``executor``.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator

from sqlalchemy.orm import Session, sessionmaker

from app.core.logging import log_event
from app.db.session import session_scope
from app.models.document import Document
from app.repositories import jobs_repo
from app.services.deletion_registry import DeletionRegistry
from app.services.status_service import Status, StatusTransitionService


@dataclass(frozen=True)
class ClaimedJob:
    job_id: str
    document_id: str
    start_stage: str
    deadline_at: datetime


class JobRunner:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Any,
        *,
        status_service: StatusTransitionService | None = None,
        deletion_registry: DeletionRegistry | None = None,
        executor: Callable[["JobRunner", ClaimedJob], None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._factory = session_factory
        self._settings = settings
        self.status_service = status_service or StatusTransitionService()
        self.deletion_registry = deletion_registry or DeletionRegistry()
        self._executor_fn = executor
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._pool = ThreadPoolExecutor(
            max_workers=settings.MAX_CONCURRENT_JOBS, thread_name_prefix="job-runner"
        )

    @contextmanager
    def session(self) -> Iterator[Session]:
        """A new session for one stage attempt; never the request session."""
        with session_scope(self._factory) as s:
            yield s

    def enqueue(self, job_id: str) -> Future:
        """Submit only the id; jobs beyond the pool size wait in the executor queue."""
        return self._pool.submit(self._run, job_id)

    def shutdown(self, wait: bool = True) -> None:
        self._pool.shutdown(wait=wait, cancel_futures=True)

    def claim(self, job_id: str) -> ClaimedJob | None:
        """Re-read state and mark the job running. Returns None (no writes) when the job or its Document is
        gone, the Document is being deleted, or the job is no longer queued."""
        with self.session() as s:
            job = jobs_repo.get(s, job_id)
            if job is None or job.status != "queued":
                return None
            doc = s.get(Document, job.document_id)
            if doc is None:
                return None
            with self.deletion_registry.guard(doc.id) as free:
                if not free:
                    log_event("job.skipped", job_id=job_id, document_id=doc.id, cause="deleting")
                    return None
                now = self._clock()
                deadline = now + timedelta(seconds=self._settings.JOB_BUDGET_S)
                jobs_repo.update_progress(
                    s, job_id, status="running", started_at=now, heartbeat_at=now, deadline_at=deadline
                )
                if doc.status == Status.PENDING.value:  # new upload; other triggers already set PROCESSING
                    self.status_service.transition(
                        s, doc.id, Status.PROCESSING, actor="worker", job_id=job_id
                    )
                s.commit()  # inside the guard, so a delete cannot interleave with the claim
                return ClaimedJob(job_id, doc.id, job.start_stage, deadline)

    def startup_sweep(self) -> dict[str, list[str]]:
        """One pass at startup (Req 23.3, design 3.5). Call before any job is submitted by new requests.

        Queued jobs of PENDING documents are re-submitted; every other unfinished job is failed and its
        PROCESSING document moves to FAILED; PROCESSING documents without an unfinished job move to FAILED.
        Returns ``{"requeued": [...], "failed_jobs": [...], "failed_documents": [...]}``."""
        from sqlalchemy import select

        from app.models.processing_job import ProcessingJob
        from app.services.job_service import PIPELINE_ORDER

        requeued: list[str] = []
        failed_jobs: list[str] = []
        failed_docs: list[str] = []
        message = "Interrupted by backend restart"
        with self.session() as s:
            jobs = list(s.scalars(
                select(ProcessingJob).where(ProcessingJob.status.in_(("queued", "running")))
                .order_by(ProcessingJob.created_at, ProcessingJob.id)
            ))
            handled_docs: set[str] = set()
            now = self._clock()
            for job in jobs:
                handled_docs.add(job.document_id)
                doc = s.get(Document, job.document_id)
                if job.status == "queued" and doc is not None and doc.status == Status.PENDING.value:
                    requeued.append(job.id)
                    continue
                stage = job.current_stage or job.start_stage
                jobs_repo.update_progress(
                    s, job.id, status="failed", error_details=message, finished_at=now, heartbeat_at=now
                )
                failed_jobs.append(job.id)
                if doc is not None and doc.status == Status.PROCESSING.value:
                    self.status_service.transition(
                        s, doc.id, Status.FAILED, actor="system", job_id=job.id,
                        reason=message, failed_stage=stage,
                        last_error=f"{message} during stage '{stage}'.",
                    )
                    failed_docs.append(doc.id)
            orphans = s.scalars(
                select(Document).where(Document.status == Status.PROCESSING.value).order_by(Document.id)
            ).all()
            for doc in orphans:
                if doc.id in handled_docs:
                    continue
                latest = jobs_repo.list_by_document(s, doc.id)
                progress = (latest[0].stage_progress or {}) if latest else {}
                stage = next((st for st in reversed(PIPELINE_ORDER) if st in progress), "preprocessing")
                self.status_service.transition(
                    s, doc.id, Status.FAILED, actor="system", reason=message, failed_stage=stage,
                    last_error=f"{message} during stage '{stage}'.",
                )
                failed_docs.append(doc.id)
            s.commit()
        for job_id in requeued:
            self.enqueue(job_id)
        if requeued or failed_jobs or failed_docs:
            log_event("job.startup_sweep", requeued=len(requeued), failed_jobs=len(failed_jobs),
                      failed_documents=len(failed_docs))
        return {"requeued": requeued, "failed_jobs": failed_jobs, "failed_documents": failed_docs}

    def _run(self, job_id: str) -> None:
        try:
            claimed = self.claim(job_id)
            if claimed is None or self._executor_fn is None:
                return
            self._executor_fn(self, claimed)
        except Exception as exc:  # a worker must never die silently
            log_event("job.run_error", level="error", job_id=job_id, error=type(exc).__name__)
