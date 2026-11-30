"""OCR orchestration (task 14.3; Req 4.1, 4.3-4.6, 3.6).

Sends each given page's OCR-input image to the engine through the timeout runner and stores
exactly one ``ocr_results`` row per page: ``completed`` (empty text allowed) or ``failed`` with
the reason. Rows of pages not processed here (e.g. failed preprocessing) are kept. The result
carries ``failed_stage='ocr'`` when every page failed; status changes belong to the runner.
Callers own commit/rollback of ``session``.
"""
from __future__ import annotations

import inspect
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.repositories import ocr_results_repo
from app.services.ai.ocr import OcrEngine, OcrPageResult
from app.services.ocr_timeout import OcrTimeoutError, run_with_timeout
from app.services.ocr_worker import STARTUP_TIMEOUT_S
from app.services.preprocessing.page_store import PageImageStore

logger = logging.getLogger(__name__)

FAILED_STAGE = "ocr"
ALL_PAGES_FAILED = "OCR failed for every page"


@dataclass
class OcrStageResult:
    pages_total: int
    succeeded_pages: list[int] = field(default_factory=list)  # includes pages with empty text
    failed_pages: dict[int, str] = field(default_factory=dict)  # page -> error message

    @property
    def ok(self) -> bool:
        return bool(self.succeeded_pages)

    @property
    def failed_stage(self) -> str | None:
        return None if self.ok else FAILED_STAGE

    @property
    def error(self) -> str | None:
        if self.ok:
            return None
        first = next(iter(self.failed_pages.values()), None)
        return f"{ALL_PAGES_FAILED}: {first}" if first else ALL_PAGES_FAILED


def heartbeat_interval_s(settings: Any) -> float:
    """Startup heartbeat period: min(30, STUCK_JOB_S / 4) seconds."""
    return min(30.0, float(getattr(settings, "STUCK_JOB_S", 120)) / 4)


def _check_startup_budget(settings: Any) -> None:
    budget = getattr(settings, "JOB_BUDGET_S", None)
    if budget is not None and STARTUP_TIMEOUT_S > float(budget):
        logger.warning(
            "OCR STARTUP_TIMEOUT_S (%s s) exceeds JOB_BUDGET_S (%s s); startup is capped by the remaining budget",
            STARTUP_TIMEOUT_S, budget,
        )


def _call_engine(engine: OcrEngine, image_path, page: int, timeout_s: float, grace_s: float) -> OcrPageResult:
    # Thread mode: the engine object and its callable are not picklable. Process isolation,
    # when enabled, is handled inside the engine (PaddleOcrEngine).
    return run_with_timeout(
        lambda: engine.extract_text(image_path, page, timeout_s), timeout_s + grace_s, isolate_process=False
    )


def run_ocr(
    session: Session,
    *,
    document_id: str,
    pages: Iterable[int],
    engine: OcrEngine,
    settings: Any,
    store: PageImageStore | None = None,
    on_page: Callable[[int, int], None] | None = None,
    grace_s: float = 2.0,
    startup_max_wait_s: float | None = None,
) -> OcrStageResult:
    """OCR every page in ``pages`` (1-based) and upsert one row each. Never raises for a page failure.

    ``on_page(done, total)`` is called after every page (heartbeat hook) and, as ``on_page(0, total)``,
    during engine startup. ``grace_s`` is the slack between the engine's own timeout and the runner's
    outer timeout. ``startup_max_wait_s`` caps the engine startup wait (remaining job budget).
    """
    page_list = sorted(set(pages))
    store = store or PageImageStore(settings.DATA_DIR)
    timeout_s = float(settings.OCR_PAGE_TIMEOUT_S)
    engine_name = str(getattr(settings, "OCR_ENGINE", "paddleocr"))
    result = OcrStageResult(pages_total=len(page_list))

    # Engines with a persistent worker load their model here, outside the per-page timers.
    prepare = getattr(engine, "prepare", None)
    if page_list and callable(prepare):
        _check_startup_budget(settings)
        kwargs: dict[str, Any] = {}
        params = inspect.signature(prepare).parameters
        if "heartbeat" in params and on_page is not None:
            # Startup (model load) can outlast STUCK_JOB_S: keep the job heartbeat fresh while waiting.
            kwargs["heartbeat"] = lambda: on_page(0, len(page_list))
            kwargs["interval_s"] = heartbeat_interval_s(settings)
        if "max_wait_s" in params and startup_max_wait_s is not None:
            kwargs["max_wait_s"] = startup_max_wait_s
        prepare(**kwargs)

    for done, page in enumerate(page_list, start=1):
        try:
            image_path = store.resolve(document_id, page, "ocr")
            res = _call_engine(engine, image_path, page, timeout_s, grace_s)
            if res.status == "succeeded":
                ocr_results_repo.upsert_page(
                    session,
                    document_id=document_id,
                    page_number=page,
                    ocr_engine=engine_name,
                    status="completed",
                    extracted_text=res.text or "",
                    processing_time_ms=res.processing_time_ms,
                    bounding_boxes=res.bounding_boxes,
                )
                result.succeeded_pages.append(page)
            else:
                raise RuntimeError(res.error_details or "OCR failed")
        except Exception as exc:  # noqa: BLE001 - one page never stops the others
            if isinstance(exc, OcrTimeoutError):
                msg = f"OCR timed out after {exc.timeout_s:g} s"
            else:
                msg = str(exc) or type(exc).__name__
                if not isinstance(exc, RuntimeError):
                    msg = f"{type(exc).__name__}: {msg}" if str(exc) else type(exc).__name__
            logger.warning("OCR failed for page %s of document %s: %s", page, document_id, msg)
            result.failed_pages[page] = msg
            ocr_results_repo.upsert_page(
                session,
                document_id=document_id,
                page_number=page,
                ocr_engine=engine_name,
                status="failed",
                extracted_text="",
                error_details=f"page {page}: {msg}"[:2000],
            )
        if on_page is not None:
            on_page(done, len(page_list))
    return result
