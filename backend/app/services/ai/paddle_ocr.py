"""PaddleOCR 3.x engine (task 14.2).

Follows the spike results in ``docs/spikes/paddleocr.md`` and ``paddleocr-connectivity.md``:
the 3.x ``predict`` API, ``enable_mkldnn=False``, the mobile models, and
``PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`` set before ``paddleocr`` is imported.
``paddleocr`` is imported lazily, so the application starts without it.

With ``isolate_process`` (the default setting) pages run in ONE persistent worker process
(``PersistentOcrWorker``) that builds the pipeline once; a page timeout kills the worker and the next
page respawns it. Without it the pipeline is built once in this process, the per-call timeout is a
thread timeout and the engine lock is held until the native call returns, even after a timeout.
"""

from __future__ import annotations

import functools
import logging
import os
import threading
import time
from dataclasses import dataclass
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.offline import PADDLE_SOURCE_CHECK_VALUE, PADDLE_SOURCE_CHECK_VAR
from app.services.ai.ocr import OcrPageResult
from app.services.ocr_timeout import OcrTimeoutError, OcrWorkerError, run_with_timeout
from app.services.ocr_worker import PersistentOcrWorker

logger = logging.getLogger(__name__)

DEFAULT_DET_MODEL = "PP-OCRv5_mobile_det"
DEFAULT_EN_REC_MODEL = "en_PP-OCRv5_mobile_rec"


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    box: tuple[int, int, int, int]  # x_min, y_min, x_max, y_max
    polygon: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class ParsedOcr:
    text: str
    lines: tuple[OcrLine, ...]
    confidence: float | None  # mean line confidence, None when no text was found
    elapsed_ms: int


def _plain(value: Any) -> Any:
    """Convert numpy arrays and scalars to plain Python values."""
    if hasattr(value, "tolist"):
        return value.tolist()
    return value


def _get(item: Any, key: str) -> Any:
    try:
        return item[key]
    except (KeyError, TypeError, IndexError):
        return None


def parse_paddle_result(result: Any, elapsed_ms: int | float = 0) -> ParsedOcr:
    """Convert the result of ``PaddleOCR.predict`` (3.x) into a ``ParsedOcr``.

    ``result`` is the list returned by ``predict`` (one dict-like per image) or one such item.
    Reads the parallel sequences ``rec_texts``, ``rec_scores``, ``rec_boxes`` and ``rec_polys``;
    missing keys are tolerated. A box is derived from the polygon when ``rec_boxes`` is absent.
    """
    items = [result] if isinstance(result, dict) or hasattr(result, "keys") else list(result or [])
    lines: list[OcrLine] = []
    for item in items:
        texts = _plain(_get(item, "rec_texts")) or []
        scores = _plain(_get(item, "rec_scores")) or []
        boxes = _plain(_get(item, "rec_boxes"))
        polys = _plain(_get(item, "rec_polys"))
        boxes = [] if boxes is None else list(boxes)
        polys = [] if polys is None else [_plain(p) for p in polys]
        for i, text in enumerate(texts):
            score = float(scores[i]) if i < len(scores) else 0.0
            poly = tuple((int(x), int(y)) for x, y in polys[i]) if i < len(polys) else ()
            if i < len(boxes):
                x0, y0, x1, y1 = (int(v) for v in boxes[i])
            elif poly:
                xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            else:
                x0 = y0 = x1 = y1 = 0
            lines.append(OcrLine(str(text), score, (x0, y0, x1, y1), poly))
    confidence = sum(line.confidence for line in lines) / len(lines) if lines else None
    return ParsedOcr(
        text="\n".join(line.text for line in lines),
        lines=tuple(lines),
        confidence=confidence,
        elapsed_ms=int(round(elapsed_ms)),
    )


def _build_pipeline(lang: str, det_model: str, rec_model: str | None):
    """Import paddleocr lazily (after the model-source flag is set) and build the pipeline."""
    os.environ.setdefault(PADDLE_SOURCE_CHECK_VAR, PADDLE_SOURCE_CHECK_VALUE)
    from paddleocr import PaddleOCR

    kwargs: dict[str, Any] = dict(
        lang=lang,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,
        text_detection_model_name=det_model,
    )
    if rec_model:
        kwargs["text_recognition_model_name"] = rec_model
    return PaddleOCR(**kwargs)


def _predict(pipeline, image_path: str) -> ParsedOcr:
    start = time.perf_counter()
    result = pipeline.predict(image_path)
    return parse_paddle_result(result, (time.perf_counter() - start) * 1000)


def _make_worker_ocr(lang: str, det_model: str, rec_model: str | None):
    """Worker ``init_fn``: runs once inside the worker process; module level so spawn can import it."""
    pipeline = _build_pipeline(lang, det_model, rec_model)
    return lambda image_path: _predict(pipeline, image_path)


class PaddleOcrEngine:
    """``OcrEngine`` implementation backed by PaddleOCR 3.x. Never raises from ``extract_text``."""

    def __init__(
        self,
        lang: str = "en",
        isolate_process: bool | None = None,
        det_model: str = DEFAULT_DET_MODEL,
        rec_model: str | None = None,
    ) -> None:
        self.lang = lang
        self.isolate_process = isolate_process
        self.det_model = det_model
        self.rec_model = rec_model if rec_model is not None else (DEFAULT_EN_REC_MODEL if lang == "en" else None)
        self._lock = threading.Lock()
        self._pipeline = None
        self._worker: PersistentOcrWorker | None = None
        self._worker_lock = threading.Lock()

    def _isolated(self) -> bool:
        if self.isolate_process is not None:
            return self.isolate_process
        from app.config import get_settings

        return get_settings().OCR_ISOLATE_PROCESS

    def _in_process_call(self, image_path: str) -> ParsedOcr:
        # The lock is taken inside the call thread, so after a soft timeout it stays held
        # until the native call returns and later pages wait (and time out) behind it.
        with self._lock:
            if self._pipeline is None:
                self._pipeline = _build_pipeline(self.lang, self.det_model, self.rec_model)
            return _predict(self._pipeline, image_path)

    def _get_worker(self) -> PersistentOcrWorker:
        with self._worker_lock:
            if self._worker is None:
                init_fn = functools.partial(_make_worker_ocr, self.lang, self.det_model, self.rec_model)
                self._worker = PersistentOcrWorker(init_fn)
            return self._worker

    def prepare(
        self,
        heartbeat: Callable[[], None] | None = None,
        interval_s: float = 30.0,
        max_wait_s: float | None = None,
    ) -> None:
        """Start the worker (model load) before the per-page timers begin. Never raises.

        ``heartbeat`` is called at least every ``interval_s`` seconds while waiting, and ``max_wait_s``
        (remaining job budget) caps the wait. A startup failure is reported by the first ``extract_text``
        call as a failed page.
        """
        if not self._isolated():
            return
        try:
            self._get_worker().ensure_started(heartbeat=heartbeat, interval_s=interval_s, max_wait_s=max_wait_s)
        except Exception as exc:  # noqa: BLE001
            logger.warning("OCR worker startup failed: %s", exc)

    def diagnostics(self) -> dict:
        """Worker pid, engine initialisations and pages served (process mode); {} otherwise."""
        return self._worker.diagnostics() if self._worker is not None else {}

    def shutdown(self) -> None:
        """Terminate the persistent worker, if any."""
        if self._worker is not None:
            self._worker.shutdown()

    def run(self, image_path: Path, timeout_s: float) -> ParsedOcr:
        """OCR one image and return the parsed result. Raises on timeout or engine error."""
        path = str(image_path)
        if self._isolated():
            return self._get_worker().run(path, timeout_s)
        return run_with_timeout(functools.partial(self._in_process_call, path), timeout_s, isolate_process=False)

    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult:
        try:
            parsed = self.run(image_path, timeout_s)
        except OcrTimeoutError as exc:
            return OcrPageResult(page_number, "failed", error_details=f"OCR timed out after {exc.timeout_s} s")
        except OcrWorkerError as exc:
            return OcrPageResult(page_number, "failed", error_details=f"OCR worker error: {exc}")
        except Exception as exc:  # noqa: BLE001 - engine errors become a failed page
            logger.warning("OCR failed for page %s: %s: %s", page_number, type(exc).__name__, exc)
            return OcrPageResult(page_number, "failed", error_details=f"{type(exc).__name__}: {exc}")
        boxes = [
            {
                "box": [list(p) for p in (line.polygon or _rect_polygon(line.box))],
                "text": line.text,
                "confidence": line.confidence,
            }
            for line in parsed.lines
        ]
        return OcrPageResult(
            page_number,
            "succeeded",
            text=parsed.text,
            confidence=parsed.confidence,
            bounding_boxes=boxes or None,
            processing_time_ms=parsed.elapsed_ms,
        )


def _rect_polygon(box: tuple[int, int, int, int]) -> tuple[tuple[int, int], ...]:
    x0, y0, x1, y1 = box
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
