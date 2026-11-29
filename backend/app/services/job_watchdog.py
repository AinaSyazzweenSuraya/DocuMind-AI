"""JobWatchdog: fails stuck ``running`` jobs (task 16.16, design 3.5, Req 23.7).

Every ``interval_s`` (30 s) it selects running jobs whose ``deadline_at`` has passed or whose heartbeat is
older than ``STUCK_JOB_S``, marks each job ``failed`` and moves its PROCESSING Document to FAILED with the
job's ``current_stage``. A late worker's writes are discarded by the fencing in ``StageExecutor`` because the
job is no longer ``running``. A worker thread that never returns keeps its pool slot (known limitation,
OI-46); the startup sweep repairs the state after a restart.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from app.core.logging import log_event
from app.models.document import Document
from app.repositories import jobs_repo
from app.services.status_service import Status

DEFAULT_INTERVAL_S = 30.0


class JobWatchdog:
    def __init__(
        self,
        runner: Any,
        settings: Any,
        *,
        interval_s: float = DEFAULT_INTERVAL_S,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._runner = runner
        self._settings = settings
        self._interval = interval_s
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- lifecycle -----------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="job-watchdog", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.tick()
            except Exception as exc:  # the watchdog must survive a failed pass
                log_event("job.watchdog_error", level="error", error=type(exc).__name__)

    # -- one pass ------------------------------------------------------------------------------
    def tick(self) -> list[str]:
        """Fail every stuck job once. Returns the ids of the jobs failed in this pass."""
        now = self._clock()
        timeout = timedelta(seconds=self._settings.STUCK_JOB_S)
        with self._runner.session() as s:
            candidates = [j.id for j in jobs_repo.list_stale_running(s, now, timeout)]
        failed: list[str] = []
        for job_id in candidates:
            if self._fail_one(job_id, now, timeout):
                failed.append(job_id)
        return failed

    def _fail_one(self, job_id: str, now: datetime, timeout: timedelta) -> bool:
        with self._runner.session() as s:
            job = jobs_repo.get(s, job_id)  # re-read: the worker may have finished since the scan
            if job is None or job.status != "running":
                return False
            deadline = _aware(job.deadline_at)
            if deadline is not None and deadline < now:
                minutes = max(1, self._settings.JOB_BUDGET_S // 60)
                reason = f"Job exceeded the {minutes}-minute budget"
            else:
                last = _aware(job.heartbeat_at or job.started_at)
                if last is None or last >= now - timeout:
                    return False
                reason = f"Job made no progress for {self._settings.STUCK_JOB_S} s"
            stage = job.current_stage or job.start_stage
            jobs_repo.update_progress(
                s, job.id, status="failed", error_details=reason, finished_at=now, heartbeat_at=now
            )
            doc = s.get(Document, job.document_id)
            if doc is not None and doc.status == Status.PROCESSING.value:
                self._runner.status_service.transition(
                    s, doc.id, Status.FAILED, actor="system", job_id=job.id, reason=reason,
                    failed_stage=stage, last_error=f"{reason} during stage '{stage}'.",
                )
            s.commit()
        log_event("job.watchdog_failed", job_id=job_id, stage=stage, reason=reason)
        return True


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
