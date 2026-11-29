"""OCR stage: the OcrEngine Protocol and its result type (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class OcrPageResult:
    page_number: int
    status: Literal["succeeded", "failed"]
    text: str = ""
    confidence: float | None = None
    error_details: str | None = None
    # [{box: [[x, y] * 4], text, confidence}] when the engine returns boxes
    bounding_boxes: list | None = None
    processing_time_ms: int | None = None


@runtime_checkable
class OcrEngine(Protocol):
    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult: ...
