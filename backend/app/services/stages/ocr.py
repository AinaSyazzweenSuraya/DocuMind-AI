"""OCR stage body (task 16.7): runs the engine on every page that has a stored OCR-input image."""
from __future__ import annotations

from app.models.document import Document
from app.repositories import ocr_results_repo
from app.services.ai.ocr_stage import run_ocr
from app.services.preprocessing.page_store import PageImageStore
from app.services.stage_executor import PermanentStageError
from app.services.stages.base import StageContext, StageOutcome, register_stage

STAGE = "ocr"


@register_stage(STAGE)
def run(ctx: StageContext, timeout_s: float) -> StageOutcome:
    engine = ctx.deps.ocr_engine()
    store = PageImageStore(ctx.settings.DATA_DIR)
    with ctx.runner.session() as s:
        doc = s.get(Document, ctx.claimed.document_id)
        if doc is None:
            raise PermanentStageError("document no longer exists")
        total = int(ctx.state.get("pages_total") or doc.page_count or 1)
        pages = ctx.state.get("preprocessed_pages")
        if pages is None:  # resumed at ocr: reuse the stored images
            pages = [p for p in range(1, total + 1) if store.resolve(doc.id, p, "ocr").exists()]
        # A page without an image (preprocessing failed for it) still gets its row.
        have_rows = {r.page_number for r in ocr_results_repo.list_by_document(s, doc.id)}
        for page in range(1, total + 1):
            if page not in pages and page not in have_rows:
                ocr_results_repo.upsert_page(
                    s,
                    document_id=doc.id,
                    page_number=page,
                    ocr_engine=str(getattr(ctx.settings, "OCR_ENGINE", "paddleocr")),
                    status="failed",
                    error_details=f"page {page}: no preprocessed image",
                )
        s.commit()

        def on_page(done: int, count: int) -> None:
            s.commit()  # release the write lock before the heartbeat opens its own session
            ctx.executor.heartbeat(ctx.claimed, STAGE, pages_done=done, pages_total=count)

        result = run_ocr(
            s, document_id=doc.id, pages=pages, engine=engine, settings=ctx.settings, store=store, on_page=on_page,
            startup_max_wait_s=max(0.0, ctx.executor.remaining(ctx.claimed)),
        )
        s.commit()
    return StageOutcome(ok=result.ok, error=result.error)
