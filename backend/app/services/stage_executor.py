"""Stage executor: retries, timeouts, heartbeat, job budget and fencing (task 16.5, design 3.5).

Used by the stage runner (task 16.7). Sleep and clock are injectable; the clock defaults to the runner's.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.repositories import jobs_repo
from app.services import job_service
from app.services.job_runner import ClaimedJob, JobRunner
from app.services.status_service import Status

T = TypeVar("T")
BACKOFF_S = (1.0, 2.0, 4.0)


class StageTimeout(Exception):
    """A stage attempt exceeded its timeout."""


class PermanentStageError(Exception):
    """An error that must not be retried."""


class BudgetExceeded(Exception):
    pass


@dataclass(frozen=True)
class StageResult:
    status: str  # "ok" | "failed" | "fenced"
    value: Any = None
    error: str | None = None


class StageExecutor:
    def __init__(
        self,
        runner: JobRunner,
        settings: Any,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._runner = runner
        self._settings = settings
        self._sleep = sleep
        self._clock = clock or runner._clock

    def remaining(self, claimed: ClaimedJob) -> float:
        return (claimed.deadline_at - self._clock()).total_seconds()

    def budget_message(self) -> str:
        return f"Job budget of {self._settings.JOB_BUDGET_S} s exceeded"

    # -- fencing -------------------------------------------------------------------------------
    def fenced_write(self, claimed: ClaimedJob, writer: Callable[[Session], T]) -> tuple[bool, T | None]:
        """Run ``writer`` and commit only while the job is still ``running``; otherwise discard."""
        with self._runner.session() as s:
            job = jobs_repo.get(s, claimed.job_id)
            if job is None or job.status != "running":
                s.rollback()
                log_event("job.write_discarded", job_id=claimed.job_id)
                return False, None
            value = writer(s)
            s.commit()
            return True, value

    def heartbeat(
        self, claimed: ClaimedJob, stage: str, *, pages_done: int | None = None, pages_total: int | None = None
    ) -> bool:
        """Refresh ``heartbeat_at`` and ``current_stage`` (per attempt and per page)."""
        fields: dict[str, Any] = {}
        if pages_done is not None:
            fields["pages_done"] = pages_done
        if pages_total is not None:
            fields["pages_total"] = pages_total
        ok, _ = self.fenced_write(
            claimed,
            lambda s: job_service.update_stage_progress(
                s, claimed.job_id, stage, current_stage=stage, **fields
            ),
        )
        if ok:
            self._beat(claimed)
        return ok

    def _beat(self, claimed: ClaimedJob) -> None:
        self.fenced_write(claimed, lambda s: jobs_repo.touch_heartbeat(s, claimed.job_id, self._clock()))

    # -- terminal failure ----------------------------------------------------------------------
    def fail_job(self, claimed: ClaimedJob, stage: str, message: str) -> bool:
        """Job failed + Document PROCESSING to FAILED with ``failed_stage`` and ``last_error``."""
        now = self._clock()

        def write(s: Session) -> None:
            progress = {k: dict(v) for k, v in (jobs_repo.get(s, claimed.job_id).stage_progress or {}).items()}
            entry = job_service.new_stage_progress(**{**(progress.get(stage) or {}), "status": "failed",
                                                      "error": message, "finished_at": now.isoformat()})
            progress[stage] = entry
            jobs_repo.update_progress(
                s, claimed.job_id, status="failed", current_stage=stage, stage_progress=progress,
                error_details=message, finished_at=now, heartbeat_at=now,
            )
            self._runner.status_service.transition(
                s, claimed.document_id, Status.FAILED, actor="worker", job_id=claimed.job_id,
                failed_stage=stage, last_error=message,
            )

        ok, _ = self.fenced_write(claimed, write)
        return ok

    # -- retry loop ----------------------------------------------------------------------------
    def run_stage_with_retry(
        self, claimed: ClaimedJob, stage: str, fn: Callable[[float], T], stage_timeout_s: float
    ) -> StageResult:
        """Call ``fn(timeout_s)`` up to 1 + STAGE_MAX_RETRIES times. Returns ``ok`` with the value,
        ``failed`` (job and Document already failed) or ``fenced`` (job no longer running)."""
        max_retries = self._settings.STAGE_MAX_RETRIES
        last_error = ""
        attempt = 0
        while True:
            attempt += 1
            remaining = self.remaining(claimed)
            if remaining <= 0:
                return self._terminal(claimed, stage, self.budget_message())
            ok, _ = self.fenced_write(
                claimed,
                lambda s: job_service.update_stage_progress(
                    s, claimed.job_id, stage, current_stage=stage, status="running", attempts=attempt,
                    started_at=self._clock().isoformat(),
                ),
            )
            if not ok:
                return StageResult("fenced")
            try:
                value = self._call(fn, min(stage_timeout_s, remaining))
            except Exception as exc:  # noqa: BLE001 - classified below
                last_error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                log_event("stage.attempt_failed", level="warning", job_id=claimed.job_id, stage=stage,
                          attempt=attempt, error=type(exc).__name__)
                if isinstance(exc, PermanentStageError) or attempt > max_retries:
                    return self._terminal(claimed, stage, last_error)
                backoff = BACKOFF_S[min(attempt - 1, len(BACKOFF_S) - 1)]
                if backoff >= self.remaining(claimed):
                    return self._terminal(claimed, stage, self.budget_message())
                self._sleep(backoff)
                continue
            ok, _ = self.fenced_write(
                claimed,
                lambda s: job_service.update_stage_progress(
                    s, claimed.job_id, stage, status="succeeded", finished_at=self._clock().isoformat()
                ),
            )
            return StageResult("ok", value) if ok else StageResult("fenced")

    def _terminal(self, claimed: ClaimedJob, stage: str, message: str) -> StageResult:
        if self.fail_job(claimed, stage, message):
            return StageResult("failed", error=message)
        return StageResult("fenced", error=message)

    @staticmethod
    def _call(fn: Callable[[float], T], timeout_s: float) -> T:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-attempt")
        try:
            future = pool.submit(fn, timeout_s)
            try:
                return future.result(timeout=timeout_s)
            except FutureTimeout:
                raise StageTimeout(f"stage attempt exceeded {timeout_s:g} s") from None
        finally:
            pool.shutdown(wait=False)
