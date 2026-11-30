"""Validation stage body (task 31.5; Req 7.1, 7.6, 7.10).

Runs only after a succeeded extraction (an invalid or failed extraction already escalates with
``extraction_invalid``). The input comes from ``validation_service.select_validation_input`` and the stored
``validation_results`` are replaced. The stage never sets the status: the end-of-run ``decide_escalation``
moves the Document to NEEDS_REVIEW (``validation_failed``) or COMPLETED.
"""
from __future__ import annotations

from app.models.document import Document
from app.repositories import extraction_records_repo, validation_results_repo
from app.services import validation_service
from app.services.stage_executor import PermanentStageError
from app.services.stages.base import StageContext, StageOutcome, register_stage

STAGE = "validation"


@register_stage(STAGE)
def run(ctx: StageContext, timeout_s: float) -> StageOutcome:
    if ctx.deps.validator is None:
        return StageOutcome()  # direct StageDeps users (older tests) that configure no validator run none
    validator = ctx.deps.validator()
    document_id = ctx.claimed.document_id
    with ctx.runner.session() as s:
        doc = s.get(Document, document_id)
        if doc is None:
            raise PermanentStageError("document no longer exists")
        record = extraction_records_repo.latest(s, document_id)
        if record is None or record.extraction_status != "succeeded":
            return StageOutcome(escalates_early=True)
        document_type = doc.document_type
        data = validation_service.select_validation_input(s, document_id)
        results = validator.validate(document_id, document_type, data)
        validation_results_repo.replace_for_document(
            s,
            document_id,
            [
                {"validation_rule": r.rule_name, "result": "pass" if r.passed else "fail", "details": r.details or ""}
                for r in results
            ],
        )
        s.commit()
    return StageOutcome()
