"""Extraction stage: the Extractor Protocol, ExtractionOutcome and OllamaExtractor (design §3.4, §6)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import ValidationError

from app.schemas.extraction import lenient_for, schema_for
from app.services.ai.ollama_client import OllamaClient
from app.services.ai.prompts.registry import PromptRegistry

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


_THINK_RE = re.compile(r"^\s*<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```\s*$")

_REPAIR_SUFFIX = (
    "\n\nYour previous reply was not a valid JSON object. Reply again with only the JSON object "
    "described above, with no commentary."
)


def strip_reasoning(raw: str) -> str:
    """Remove a leading ``<think>...</think>`` block (an unclosed one removes everything)."""
    stripped = _THINK_RE.sub("", raw, count=1)
    if stripped == raw and raw.lstrip().lower().startswith("<think>"):
        return ""
    return stripped


def parse_json_object(raw: str) -> dict[str, Any] | None:
    """Leniently parse the first JSON object in ``raw`` (after reasoning/code fences); None if none."""
    text = _FENCE_RE.sub("", strip_reasoning(raw).strip()).strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        pass
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text, start)
        except ValueError:
            start = text.find("{", start + 1)
            continue
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    return None


def _join(*parts: str | None) -> str | None:
    joined = "; ".join(p for p in parts if p)
    return joined or None


class OllamaExtractor:
    """Extracts typed fields with the local LLM using lenient parsing.

    Model output is always preserved in ``raw_output``. Unparsable output (after at most one
    repair re-prompt) gives ``failed`` with data None; an object failing the Strict schema gives
    ``invalid``. Both are review reasons, not technical errors. Transport failures raise ``LlmUnavailable`` (from the client).
    """

    def __init__(self, client: OllamaClient, prompts: PromptRegistry) -> None:
        self._client = client
        self._prompts = prompts

    def extract(self, text: str, document_type: str, timeout_s: float) -> ExtractionOutcome:
        rendered = self._prompts.extract(document_type, text)
        truncation = rendered.truncation.detail() if rendered.truncation else None
        raw = self._client.generate_json(rendered.text, timeout_s)
        data = parse_json_object(raw)
        if data is None:
            raw = self._client.generate_json(rendered.text + _REPAIR_SUFFIX, timeout_s)
            data = parse_json_object(raw)
        if data is None:
            return ExtractionOutcome(
                raw, None, "failed", _join("The model output is not a JSON object", truncation)
            )
        problems: list[str] = []
        try:
            lenient_for(document_type).model_validate(data)
        except ValidationError as exc:
            problems.append(f"Lenient shape: {_summarize(exc)}")
        try:
            schema_for(document_type).model_validate(data)
        except ValidationError as exc:
            problems.append(f"Strict validation failed: {_summarize(exc)}")
            return ExtractionOutcome(raw, data, "invalid", _join(*problems, truncation))
        return ExtractionOutcome(raw, data, "succeeded", truncation)


def _summarize(exc: ValidationError) -> str:
    return ", ".join(
        f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in exc.errors()
    )
