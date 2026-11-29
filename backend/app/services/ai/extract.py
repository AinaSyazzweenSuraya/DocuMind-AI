"""Extraction stage: the Extractor Protocol and ExtractionOutcome (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

ExtractionStatus = Literal["succeeded", "invalid", "failed"]


@dataclass(frozen=True)
class ExtractionOutcome:
    raw_output: str
    data: dict[str, Any] | None
    status: ExtractionStatus
    error_details: str | None = None


@runtime_checkable
class Extractor(Protocol):
    def extract(self, text: str, document_type: str, timeout_s: float) -> ExtractionOutcome: ...
