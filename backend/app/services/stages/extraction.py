"""Extraction stage body (task 24.6; Req 6.1, 6.7, 6.8, 14.7).

Runs for a classified document (classification escalates early otherwise). ``invalid`` and ``failed``
(unparsable) outputs are stored and are results, not errors: ``decide_escalation`` turns them into
NEEDS_REVIEW with ``extraction_invalid``. ``LlmUnavailable`` (and any transport error) raises so the
stage executor retries; on the last attempt the ``failed`` record is stored first (Req 6.8) and the
executor then ends the run FAILED with ``failed_stage='extraction'``. No stage sets the status.
"""
from __future__ import annotations

from app.models.document import Document
from app.repositories import jobs_repo, ocr_results_repo
from app.services import extraction_service
from app.services.stage_executor import PermanentStageError
from app.services.stages.base import StageContext, StageOutcome, register_stage

STAGE = "extraction"
EXTRACTABLE = ("invoice", "receipt", "contract")


@register_stage(STAGE)
def run(ctx: StageContext, timeout_s: float) -> StageOutcome:
    if ctx.deps.extractor is None:
        raise PermanentStageError("no extractor is configured")
    extractor = ctx.deps.extractor()
    document_id = ctx.claimed.document_id
    with ctx.runner.session() as s:
        doc = s.get(Document, document_id)
        if doc is None:
            raise PermanentStageError("document no longer exists")
        document_type = doc.document_type
        text = "\n".join(
            r.extracted_text or "" for r in ocr_results_repo.list_by_document(s, document_id) if r.status == "completed"
        )
    if document_type not in EXTRACTABLE or not text.strip():
        return StageOutcome(escalates_early=True)  # decide_escalation names the reason
    model = ctx.settings.OLLAMA_MODEL
    attempt = ctx.state["extraction_attempts"] = ctx.state.get("extraction_attempts", 0) + 1
    try:
        with ctx.runner.session() as s:
            result = extraction_service.run_extraction(
                s, document_id=document_id, text=text, document_type=document_type, extractor=extractor,
                model=model, data_dir=ctx.settings.DATA_DIR, timeout_s=min(timeout_s, ctx.settings.EXTRACT_TIMEOUT_S), job_id=ctx.claimed.job_id,
            )
            s.commit()
    except Exception as exc:  # noqa: BLE001 - transport failure or timeout: the executor retries
        if attempt > ctx.settings.STAGE_MAX_RETRIES:
            message = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            with ctx.runner.session() as s:
                extraction_service.record_unavailable(
                    s, document_id=document_id, document_type=document_type, model=model, error=message
                )
                s.commit()
        raise
    if result.status != "succeeded" and result.error_details:
        with ctx.runner.session() as s:  # kept on the job; no failed_stage or last_error (Req 6.7)
            jobs_repo.update_progress(s, ctx.claimed.job_id, error_details=result.error_details[:2000])
            s.commit()
    return StageOutcome()
