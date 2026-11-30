"""Classification stage body (task 23.3): classify the OCR text and persist the result.

Uncertainty (empty text, unclassified or out-of-set type, confidence below the threshold) is a result:
the stage records it, skips the remaining stages with ``escalates_early`` and lets ``decide_escalation``
finish the run as NEEDS_REVIEW. A technical failure raises (``LlmUnavailable``) so the stage executor
retries it and ends FAILED with ``failed_stage='classification'``. No stage sets the status.
"""
from __future__ import annotations

from app.core.logging import log_event
from app.models.document import Document
from app.repositories import documents_repo, ocr_results_repo
from app.services.ai.classify import UNCLASSIFIED
from app.services.stage_executor import PermanentStageError
from app.services.stages.base import StageContext, StageOutcome, register_stage

STAGE = "classification"


@register_stage(STAGE)
def run(ctx: StageContext, timeout_s: float) -> StageOutcome:
    if ctx.deps.classifier is None:
        raise PermanentStageError("no classifier is configured")
    classifier = ctx.deps.classifier()
    with ctx.runner.session() as s:
        if s.get(Document, ctx.claimed.document_id) is None:
            raise PermanentStageError("document no longer exists")
        text = "\n".join(
            r.extracted_text or ""
            for r in ocr_results_repo.list_by_document(s, ctx.claimed.document_id)
            if r.status == "completed"
        )
    result = classifier.classify(text, timeout_s)  # no session held during the LLM call
    with ctx.runner.session() as s:
        documents_repo.set_classification(s, ctx.claimed.document_id, result.document_type, result.confidence)
        s.commit()
    if result.document_type != UNCLASSIFIED:
        try:  # best effort (task 39.1): keep the vector payload's document type current
            ctx.deps.vector_store().set_document_type(ctx.claimed.document_id, result.document_type)
        except Exception as exc:
            log_event("classification.vector_store_type_update_failed", level="warning",
                      document_id=ctx.claimed.document_id, error=str(exc))
    uncertain = (
        not text.strip()
        or result.document_type == UNCLASSIFIED
        or (result.confidence is not None and result.confidence < ctx.settings.CONFIDENCE_THRESHOLD)
    )
    return StageOutcome(escalates_early=uncertain)
