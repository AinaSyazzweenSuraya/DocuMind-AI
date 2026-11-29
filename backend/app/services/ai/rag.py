"""RAG stage: the RagGenerator Protocol and RagAnswer (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from app.services.ai.retrieve import SearchHit


@dataclass(frozen=True)
class RagAnswer:
    answer: str
    sources: list[SearchHit] = field(default_factory=list)


@runtime_checkable
class RagGenerator(Protocol):
    def answer(self, question: str, context: list[SearchHit], timeout_s: float) -> RagAnswer: ...
