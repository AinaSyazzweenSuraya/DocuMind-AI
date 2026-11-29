"""Preprocessing stage body (task 16.7): renders and preprocesses every page."""
from __future__ import annotations

from app.models.document import Document
from app.repositories.documents_repo import PathEscapeError
from app.services.preprocessing.processor import process_document
from app.services.stage_executor import PermanentStageError
from app.services.stages.base import StageContext, StageOutcome, register_stage

STAGE = "preprocessing"


@register_stage(STAGE)
def run(ctx: StageContext, timeout_s: float) -> StageOutcome:
    with ctx.runner.session() as s:
        doc = s.get(Document, ctx.claimed.document_id)
        if doc is None:
            raise PermanentStageError("document no longer exists")

        def on_page(done: int, total: int) -> None:
            s.commit()  # release the write lock before the heartbeat opens its own session
            ctx.executor.heartbeat(ctx.claimed, STAGE, pages_done=done, pages_total=total)

        try:
            result = process_document(
                s,
                document_id=doc.id,
                source_rel_path=doc.file_path,
                is_pdf=doc.mime_type == "application/pdf",
                page_count=doc.page_count,
                settings=ctx.settings,
                on_page=on_page,
            )
        except PathEscapeError as exc:
            raise PermanentStageError(str(exc)) from exc
        s.commit()
    ctx.state["pages_total"] = result.pages_total
    ctx.state["preprocessed_pages"] = list(result.succeeded_pages)
    return StageOutcome(ok=result.ok, error=result.error)
