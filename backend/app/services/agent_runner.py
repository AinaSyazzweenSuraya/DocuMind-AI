"""Agent runner: executes the stages chosen by ``WorkflowAgent.next_stage`` (task 50.2, Req 14).

It only selects and invokes the injected stage modules. Retries, timeouts, the job budget, fencing and the
terminal FAILED transition are those of ``StageExecutor`` (one retry mechanism); every status change goes
through ``StatusTransitionService`` (one audit row per accepted transition, with ``failed_stage`` or
``review_reason``). The end-of-run escalation is the ``pipeline._decide`` step (``decide_escalation``).
"""
from __future__ import annotations

import dataclasses
import time
from typing import Any, Callable

from app.core.logging import log_event
from app.models.document import Document
from app.services import job_service, pipeline
from app.services.ai.agent import DocumentState, SimpleAgent, WorkflowAgent
from app.services.job_runner import ClaimedJob, JobRunner
from app.services.stage_executor import StageExecutor
from app.services.stages.base import StageContext, StageDeps, get_stage_body, load_stage_modules

ESCALATION_BUDGET_S = 5.0  # Req 14.3: escalation applied within 5 s of the decision


def _state(ctx: StageContext, completed: list[str]) -> DocumentState:
    with ctx.runner.session() as s:
        snap = pipeline._snapshot(s, ctx.claimed.document_id)
        doc = s.get(Document, ctx.claimed.document_id)
        index_status = doc.index_status if doc is not None else "not_indexed"
    return dataclasses.replace(snap, index_status=index_status, completed_stages=tuple(completed))


def run_agent(ctx: StageContext, agent: WorkflowAgent) -> None:
    """Run stages chosen by ``agent`` until it returns no stage, then apply the escalation decision."""
    claimed, ex = ctx.claimed, ctx.executor
    order = job_service.PIPELINE_ORDER
    # Resume semantics (Req 23.10): stages before the start stage already ran.
    completed: list[str] = list(order[: order.index(claimed.start_stage)])
    pipeline.reset_for_start(ctx)
    while True:
        decision = agent.next_stage(_state(ctx, completed))
        stage = decision.next_stage
        if stage is None:
            break
        if stage not in order or stage in completed:
            raise ValueError(f"agent chose an invalid or repeated stage: {stage!r}")
        ctx.state["stage"] = stage
        body = get_stage_body(stage)
        if body is None:
            ex.fenced_write(
                claimed, lambda s, st=stage: job_service.update_stage_progress(s, claimed.job_id, st, status="skipped")
            )
            completed.append(stage)
            continue
        res = ex.run_stage_with_retry(
            claimed, stage, lambda timeout_s, b=body: b(ctx, timeout_s), pipeline.stage_timeout(ctx, stage)
        )
        if res.status != "ok":  # "failed": job and Document already FAILED; "fenced": no longer our job
            return
        completed.append(stage)
        outcome = res.value
        if not outcome.ok:
            ex.fail_job(claimed, stage, outcome.error or f"{stage} failed")
            return
        if outcome.escalates_early:
            break
    started = time.monotonic()
    pipeline._decide(ctx)
    elapsed = ctx.state["escalation_s"] = time.monotonic() - started
    if elapsed > ESCALATION_BUDGET_S:
        log_event("agent.escalation_slow", level="warning", job_id=claimed.job_id, seconds=round(elapsed, 3))


def make_agent_executor(
    settings: Any, deps: StageDeps, agent: WorkflowAgent | None = None, *,
    sleep: Callable[[float], None] | None = None,
) -> Callable[[JobRunner, ClaimedJob], None]:
    """Executor for ``JobRunner(executor=...)``, counterpart of ``pipeline.make_executor``."""
    load_stage_modules()
    agent = agent or SimpleAgent(settings.CONFIDENCE_THRESHOLD)

    def execute(runner: JobRunner, claimed: ClaimedJob) -> None:
        kwargs = {"sleep": sleep} if sleep is not None else {}
        executor = StageExecutor(runner, settings, **kwargs)
        ctx = StageContext(runner, executor, claimed, settings, deps)
        try:
            run_agent(ctx, agent)
        except Exception as exc:  # noqa: BLE001 - a run must end in a terminal state
            message = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            log_event("job.pipeline_error", level="error", job_id=claimed.job_id, error=type(exc).__name__)
            executor.fail_job(claimed, ctx.state.get("stage", claimed.start_stage), message)

    return execute
