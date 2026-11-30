"""RAG stage: the RagGenerator Protocol and RagAnswer (design §3.4)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from app.services.ai.ollama_client import LlmUnavailable, OllamaClient
from app.services.ai.prompts.registry import ContextChunk, PromptRegistry
from app.services.ai.retrieve import SearchHit


@dataclass(frozen=True)
class RagAnswer:
    answer: str
    sources: list[SearchHit] = field(default_factory=list)


@runtime_checkable
class RagGenerator(Protocol):
    def answer(self, question: str, context: list[SearchHit], timeout_s: float) -> RagAnswer: ...


REFUSAL_TEXT = "The documents do not contain the answer."
MAX_CITATIONS = 5


@dataclass(frozen=True)
class Citation:
    document_id: str
    original_filename: str
    page_number: int | None


def _cited_hits(used: list[int], retrieved: list[SearchHit]) -> list[SearchHit]:
    seen: set[tuple[str, int | None]] = set()
    out: list[SearchHit] = []
    for n in used:  # 1-based context numbers
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(retrieved):
            continue
        hit = retrieved[n - 1]
        key = (hit.document_id, hit.page_number)
        if key in seen:
            continue
        seen.add(key)
        out.append(hit)
    return out[:MAX_CITATIONS]


def map_citations(used: list[int], retrieved: list[SearchHit], names: dict[str, str]) -> list[Citation]:
    """Map claimed 1-based context numbers to deduplicated citations (at most 5, first-claim order)."""
    return [
        Citation(h.document_id, names.get(h.document_id) or h.original_filename or h.document_id, h.page_number)
        for h in _cited_hits(used, retrieved)
    ]


@dataclass(frozen=True)
class RagGeneration:
    """Parsed model reply. ``used_chunk_indices`` are the raw 1-based claims (not yet validated)."""

    answer: str
    used_chunk_indices: list[int] = field(default_factory=list)


_REPAIR_SUFFIX = (
    '\n\nYour previous reply was not a valid JSON object. Reply again with only the JSON object '
    '{"answer": "...", "used_chunk_indices": [<context numbers you used>]}.'
)


def _parse_generation(raw: str) -> RagGeneration | None:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("answer"), str):
        return None
    used = data.get("used_chunk_indices", data.get("used_context", []))
    if not isinstance(used, list):
        used = []
    indices = [u for u in used if isinstance(u, int) and not isinstance(u, bool)]
    return RagGeneration(data["answer"].strip(), indices)


class OllamaRag:
    """Answers from the retrieved chunks only, using the local LLM (no external API).

    ``generate`` returns the answer and the claimed 1-based chunk numbers; mapping them to
    citations is ``map_citations``. ``answer`` satisfies ``RagGenerator`` and fills ``sources``
    with the cited hits; a refusal or an answer with no valid citation yields the refusal and []. A transport failure or timeout
    raises ``LlmUnavailable``; an unparsable reply after one repair does too.
    """

    def __init__(self, client: OllamaClient, prompts: PromptRegistry) -> None:
        self._client = client
        self._prompts = prompts

    def generate(self, question: str, context: list[SearchHit], timeout_s: float) -> RagGeneration:
        if not context:
            return RagGeneration(REFUSAL_TEXT, [])
        chunks = [
            ContextChunk(h.original_filename or h.document_id, h.page_number or 1, h.text) for h in context
        ]
        prompt = self._prompts.rag_answer(question, chunks)
        parsed = _parse_generation(self._client.generate_json(prompt, timeout_s))
        if parsed is None:
            parsed = _parse_generation(self._client.generate_json(prompt + _REPAIR_SUFFIX, timeout_s))
        if parsed is None:
            raise LlmUnavailable("The language model returned an unparsable answer.")
        return parsed

    def answer(self, question: str, context: list[SearchHit], timeout_s: float) -> RagAnswer:
        gen = self.generate(question, context, timeout_s)
        if gen.answer.strip().casefold() == REFUSAL_TEXT.casefold():
            return RagAnswer(REFUSAL_TEXT, [])
        sources = _cited_hits(gen.used_chunk_indices, context)
        if not sources:
            return RagAnswer(REFUSAL_TEXT, [])
        return RagAnswer(gen.answer, sources)
