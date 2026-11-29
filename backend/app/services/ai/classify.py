"""Classification stage: the Classifier Protocol and its result type (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class ClassificationResult:
    document_type: str
    confidence: float | None


@runtime_checkable
class Classifier(Protocol):
    def classify(self, text: str, timeout_s: float) -> ClassificationResult: ...
