"""Indexing stage body (task 38.4; Req 9.6, 9.7, 9.11, 23.12; design 9.4).

Runs before classification (PIPELINE_ORDER) and reads only stored OCR text, so a Retry at indexing never
repeats OCR. ``IndexingError`` propagates so the stage executor retries (``INDEX_TIMEOUT_S`` per attempt);
after the last attempt it ends the job FAILED (``error_details`` on the job) and the Document FAILED with
``failed_stage='indexing'`` and ``last_error``. ``Indexer`` has already recorded ``index_status='failed'``
and keeps the committed chunks. Empty OCR text is not an error: no chunks, ``index_status='failed'``, and the
end-of-run ``decide_escalation`` sends the Document to NEEDS_REVIEW (``empty_text``).
"""
from __future__ import annotations

from app.services.stage_executor import PermanentStageError
from app.services.stages.base import StageContext, StageOutcome, register_stage

STAGE = "indexing"


@register_stage(STAGE)
def run(ctx: StageContext, timeout_s: float) -> StageOutcome:
    if ctx.deps.indexer is None:
        return StageOutcome()  # direct StageDeps users (older tests) that configure no indexer run none
    indexer = ctx.deps.indexer()
    try:
        # A job that starts at indexing is a Retry: reuse the stored chunks (Req 9.11).
        indexer.index_document_outcome(ctx.claimed.document_id, reuse_chunks=ctx.claimed.start_stage == STAGE)
    except LookupError as exc:
        raise PermanentStageError(str(exc)) from exc
    return StageOutcome()
