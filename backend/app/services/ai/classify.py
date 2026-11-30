"""Classification stage: the Classifier Protocol and its result type (design §3.4)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.services.ai.ollama_client import LlmUnavailable, OllamaClient
from app.services.ai.prompts.registry import EXTRACTION_TYPES, PromptRegistry

UNCLASSIFIED = "unclassified"


@dataclass(frozen=True)
class ClassificationResult:
    document_type: str
    confidence: float | None


@runtime_checkable
class Classifier(Protocol):
    def classify(self, text: str, timeout_s: float) -> ClassificationResult: ...


_REPAIR_SUFFIX = (
    "\n\nYour previous reply was not a valid JSON object. Reply again with only the JSON object "
    "{\"document_type\": \"<invoice|receipt|contract|other>\", \"confidence\": <0.0 to 1.0>}."
)


def _parse_object(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _clamp(value: object) -> float:
    """Clamp to 0.00..1.00; a missing or non-numeric confidence counts as 0.0 (escalates)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0.0
    return round(min(1.0, max(0.0, float(value))), 2)


class OllamaClassifier:
    """Classifies OCR text with the local LLM. Returns a result only: no status, no threshold.

    Uncertainty (empty text, type outside the set) is a result. Transport failures and an
    unparsable reply after one repair raise ``LlmUnavailable`` for the stage executor to retry.
    """

    def __init__(self, client: OllamaClient, prompts: PromptRegistry) -> None:
        self._client = client
        self._prompts = prompts

    def classify(self, text: str, timeout_s: float) -> ClassificationResult:
        if not text or not text.strip():
            return ClassificationResult(UNCLASSIFIED, None)
        prompt = self._prompts.classify(text).text
        data = _parse_object(self._client.generate_json(prompt, timeout_s))
        if data is None:
            data = _parse_object(self._client.generate_json(prompt + _REPAIR_SUFFIX, timeout_s))
        if data is None:
            raise LlmUnavailable("The language model returned an unparsable classification.")
        raw_type = data.get("document_type")
        doc_type = raw_type.strip().lower() if isinstance(raw_type, str) else ""
        if doc_type not in EXTRACTION_TYPES:
            return ClassificationResult(UNCLASSIFIED, None)
        return ClassificationResult(doc_type, _clamp(data.get("confidence")))
