"""Retrieval stage: VectorStore and Retriever Protocols with their value types (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class VectorPoint:
    id: str
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorHit:
    id: str
    score: float
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchHit:
    document_id: str
    chunk_id: str | None
    text: str
    score: float
    page_number: int | None = None
    document_type: str | None = None


@runtime_checkable
class VectorStore(Protocol):
    def upsert(self, points: list[VectorPoint]) -> None: ...

    def search(self, vector: list[float], top_k: int, timeout_s: float) -> list[VectorHit]: ...

    def delete_document(self, document_id: str) -> None: ...

    def set_document_type(self, document_id: str, document_type: str) -> None: ...


@runtime_checkable
class Retriever(Protocol):
    def search(self, query: str, mode: str, top_k: int) -> list[SearchHit]: ...
