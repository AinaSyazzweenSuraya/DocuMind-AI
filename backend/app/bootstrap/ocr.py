"""Constructs the OCR engine once (task 14.2). No PaddleOCR import happens here."""

from __future__ import annotations

import threading
from typing import Any

from app.services.ai.ocr import OcrEngine
from app.services.ai.paddle_ocr import PaddleOcrEngine

_engine: OcrEngine | None = None
_lock = threading.Lock()


def build_ocr_engine(settings: Any) -> OcrEngine:
    if settings.OCR_ENGINE != "paddleocr":
        raise ValueError(f"Unsupported OCR_ENGINE: {settings.OCR_ENGINE!r}")
    if not settings.OCR_ISOLATE_PROCESS:
        # D-TORCH-FIRST: in-process paddle on Windows needs torch loaded first. With the isolated worker
        # (default) the backend process never imports paddle, so nothing is imported here.
        from app.services.ai.embed import _import_sentence_transformers
        _import_sentence_transformers()
    return PaddleOcrEngine(lang=settings.OCR_LANG, isolate_process=settings.OCR_ISOLATE_PROCESS)


def get_ocr_engine(settings: Any | None = None) -> OcrEngine:
    """Return the process-wide engine, creating it on first use."""
    global _engine
    with _lock:
        if _engine is None:
            if settings is None:
                from app.config import get_settings

                settings = get_settings()
            _engine = build_ocr_engine(settings)
        return _engine


def reset_ocr_engine() -> None:
    """Drop the cached engine (tests)."""
    global _engine
    with _lock:
        _engine = None


def shutdown_ocr_engine() -> None:
    """Terminate the OCR worker process, if an engine was built (app shutdown)."""
    with _lock:
        engine = _engine
    shutdown = getattr(engine, "shutdown", None)
    if shutdown is not None:
        shutdown()
