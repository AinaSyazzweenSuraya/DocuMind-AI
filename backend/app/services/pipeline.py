"""Stage runner: executes the registered stages of a job and the end-of-run decision (task 16.7, design 3.5).

``make_executor`` returns the callable that ``JobRunner(executor=...)`` calls with a claimed job. Stages
with no registered body (classification, extraction, validation, indexing until their phases land) are
recorded as ``skipped``. A terminal stage result maps to FAILED; otherwise the run ends with
``decide_escalation`` and PROCESSING moves to COMPLETED or NEEDS_REVIEW. The job ends ``succeeded`` in
both cases.
"""
from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models.document import Document
from app.repositories import extraction_records_repo, ocr_results_repo, validation_results_repo
from app.services import job_service
from app.services.ai.agent import DocumentState, decide_escalation
from app.services.job_runner import ClaimedJob, JobRunner
from app.services.reset_service import reset_downstream
from app.services.stage_executor import StageExecutor
from app.services.stages.base import StageContext, StageDeps, get_stage_body, load_stage_modules
from app.services.status_service import Status

RESET_KEEPING_IMAGES = {"ocr"}  # start stages whose reset keeps the stored page images


def make_executor(
    settings: Any, deps: StageDeps, *, sleep: Callable[[float], None] | None = None
) -> Callable[[JobRunner, ClaimedJob], None]:
    load_stage_modules()

    def execute(runner: JobRunner, claimed: ClaimedJob) -> None:
        kwargs = {"sleep": sleep} if sleep is not None else {}
        executor = StageExecutor(runner, settings, **kwargs)
        ctx = StageContext(runner, executor, claimed, settings, deps)
        stage = claimed.start_stage
        try:
            _run(ctx)
        except Exception as exc:  # noqa: BLE001 - a run must end in a terminal state
            message = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            log_event("job.pipeline_error", level="error", job_id=claimed.job_id, error=type(exc).__name__)
            executor.fail_job(claimed, ctx.state.get("stage", stage), message)

    return execute


def stage_timeout(ctx: StageContext, stage: str) -> float:
    """Per-attempt timeout of a stage (shared with ``agent_runner``)."""
    if stage == "indexing":
        return getattr(ctx.settings, "INDEX_TIMEOUT_S", ctx.settings.JOB_BUDGET_S)
    return ctx.settings.JOB_BUDGET_S


def reset_for_start(ctx: StageContext) -> None:
    """Clear downstream data when a job starts at preprocessing or ocr (shared with ``agent_runner``)."""
    claimed = ctx.claimed
    ctx.state["stage"] = claimed.start_stage
    if claimed.start_stage in ("preprocessing", "ocr"):
        with ctx.runner.session() as s:  # after the move to PROCESSING, so a failure ends FAILED (Req 23.6)
            reset_downstream(
                s, claimed.document_id, keep_page_images=claimed.start_stage in RESET_KEEPING_IMAGES,
                vector_store=ctx.deps.vector_store(), data_dir=ctx.settings.DATA_DIR,
            )


def _run(ctx: StageContext) -> None:
    """Run the job with agent-driven stage selection; Retry resumes at ``start_stage`` (Req 14.1, 23.10)."""
    from app.services.agent_runner import run_agent  # lazy: agent_runner imports this module
    from app.services.ai.agent import SimpleAgent

    run_agent(ctx, SimpleAgent(ctx.settings.CONFIDENCE_THRESHOLD))


def _snapshot(s: Session, document_id: str) -> DocumentState:
    doc = s.get(Document, document_id)
    text = "\n".join(
        r.extracted_text or "" for r in ocr_results_repo.list_by_document(s, document_id) if r.status == "completed"
    )
    record = extraction_records_repo.latest(s, document_id)
    failures = tuple(
        r.validation_rule for r in validation_results_repo.list_by_document(s, document_id) if r.result == "fail"
    )
    return DocumentState(
        document_id=document_id, status=doc.status, document_type=doc.document_type,
        classification_confidence=doc.classification_confidence, ocr_text=text,
        extraction_status=record.extraction_status if record is not None else None,
        validation_failed=bool(failures), validation_failures=failures,
    )


def _decide(ctx: StageContext) -> None:
    claimed, ex = ctx.claimed, ctx.executor
    now = ex._clock()

    def write(s: Session) -> None:
        escalate, reason = decide_escalation(_snapshot(s, claimed.document_id), ctx.settings.CONFIDENCE_THRESHOLD)
        if escalate:
            ctx.runner.status_service.transition(
                s, claimed.document_id, Status.NEEDS_REVIEW, actor="worker", job_id=claimed.job_id,
                review_reason=reason, escalated=True,
            )
        else:
            ctx.runner.status_service.transition(
                s, claimed.document_id, Status.COMPLETED, actor="worker", job_id=claimed.job_id
            )
        job_service.update_progress(s, claimed.job_id, status="succeeded", finished_at=now, heartbeat_at=now)

    ex.fenced_write(claimed, write)
