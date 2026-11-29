"""Per-page processing, image storage and failure recording (task 13.4; Req 3.3, 3.4, 3.5, 3.10).

Opens the original under ``DATA_DIR/uploads`` read-only and writes only under
``DATA_DIR/processed/<doc_id>/``. A page that fails is recorded as an ``ocr_results`` row with
``status='failed'`` and ``error_details``; the other pages continue. If every page fails, the
result carries ``failed_stage='preprocessing'`` (the runner sets FAILED, task 16.7).
Callers own commit/rollback of ``session``.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import Image
from sqlalchemy.orm import Session

from app.repositories import ocr_results_repo
from app.repositories.documents_repo import PathEscapeError, resolve_under_data_dir
from app.services.preprocessing.page_store import PageImageStore
from app.services.preprocessing.render import PDFIUM_LOCK, load_image, render_page
from app.services.preprocessing.steps import PageImages, preprocess_page

logger = logging.getLogger(__name__)

NO_PAGE_PROCESSED = "no page could be processed"
FAILED_STAGE = "preprocessing"


@dataclass
class PreprocessResult:
    pages_total: int
    succeeded_pages: list[int] = field(default_factory=list)
    failed_pages: dict[int, str] = field(default_factory=dict)  # page -> error message

    @property
    def ok(self) -> bool:
        return bool(self.succeeded_pages)

    @property
    def failed_stage(self) -> str | None:
        return None if self.ok else FAILED_STAGE

    @property
    def error(self) -> str | None:
        return None if self.ok else NO_PAGE_PROCESSED


def _write_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        image.save(tmp, format="PNG")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _store_page(store: PageImageStore, document_id: str, page: int, images: PageImages) -> None:
    ocr_path = store.resolve(document_id, page, "ocr")
    display_path = store.resolve(document_id, page, "display")
    try:
        _write_png(images.ocr, ocr_path)
        _write_png(images.display, display_path)
    except Exception:
        ocr_path.unlink(missing_ok=True)
        display_path.unlink(missing_ok=True)
        raise


def _record_failure(session: Session, document_id: str, page: int, engine: str, error: str) -> None:
    ocr_results_repo.upsert_page(
        session,
        document_id=document_id,
        page_number=page,
        ocr_engine=engine,
        status="failed",
        extracted_text="",
        error_details=f"page {page}: {error}"[:2000],
    )


def process_document(
    session: Session,
    *,
    document_id: str,
    source_rel_path: str,
    is_pdf: bool,
    page_count: int | None,
    settings: Any,
    preprocess: Callable[[Image.Image, Any], PageImages] = preprocess_page,
    on_page: Callable[[int, int], None] | None = None,
) -> PreprocessResult:
    """Render or load each page, preprocess it and store both variants.

    ``source_rel_path`` is the Document's ``file_path`` (relative to DATA_DIR) and must be under
    ``uploads``. ``on_page(done, total)`` is called after every page (heartbeat hook). Never raises
    for a page failure; raises only when the original cannot be located.
    """
    data_dir = Path(settings.DATA_DIR)
    source = resolve_under_data_dir(data_dir, source_rel_path)
    if (data_dir.resolve() / "uploads") not in source.parents:
        raise PathEscapeError("original is not under uploads")
    store = PageImageStore(data_dir)
    engine = str(getattr(settings, "OCR_ENGINE", "paddleocr"))

    pdf: pdfium.PdfDocument | None = None
    total = 1
    open_error: str | None = None
    if is_pdf:
        try:
            with PDFIUM_LOCK:
                pdf = pdfium.PdfDocument(source)
                total = len(pdf)
        except Exception as exc:  # unreadable PDF: every page fails
            logger.warning("cannot open PDF for document %s: %s", document_id, exc)
            open_error = str(exc) or type(exc).__name__
            total = int(page_count or 1)

    result = PreprocessResult(pages_total=total)
    try:
        for page in range(1, total + 1):
            try:
                if open_error is not None:
                    raise RuntimeError(open_error)
                rendered = render_page(pdf, page - 1) if is_pdf else load_image(source)  # type: ignore[arg-type]
                images = preprocess(rendered, settings)
                _store_page(store, document_id, page, images)
                result.succeeded_pages.append(page)
            except Exception as exc:
                msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                logger.warning("page %s of document %s failed preprocessing: %s", page, document_id, msg)
                result.failed_pages[page] = msg
                _record_failure(session, document_id, page, engine, msg)
            if on_page is not None:
                on_page(page, total)
    finally:
        if pdf is not None:
            with PDFIUM_LOCK:
                pdf.close()
    return result
