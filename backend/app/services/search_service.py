"""Search service (task 40.3; Req 10.1-10.8; design 12).

Delegates to `HybridRetriever` and adds nothing else. A vector store or embedder failure surfaces as
`VectorStoreError` (SEARCH_UNAVAILABLE, 503) with no partial results.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.services.ai.retrieve import RESULT_TOP_K, HybridRetriever, KeywordIndex

MAX_QUERY_CHARS = 1000


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    mode: Literal["keyword", "semantic", "hybrid"]

    @field_validator("query")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value


class SearchResult(BaseModel):
    document_id: str
    original_filename: str | None = None
    page_number: int = Field(ge=1)
    chunk_index: int = Field(ge=0)
    chunk_text: str
    score: float


def build_retriever(app: Any) -> HybridRetriever:
    """Assemble the retriever from the app's engine, vector store and embedder."""
    state = app.state
    settings = state.settings
    stages = getattr(state, "stages", None)

    from app.bootstrap.vectors import resolve_vector_store

    vectors = resolve_vector_store(app)
    embedder = getattr(stages, "embedder", None) or getattr(state, "embedder", None)
    if embedder is None:
        from app.bootstrap.embedder import get_embedder

        embedder = get_embedder(settings)
    return HybridRetriever(
        KeywordIndex(state.engine), vectors, embedder, timeout_s=settings.VECTOR_TIMEOUT_S
    )


def search(retriever: HybridRetriever, query: str, mode: str) -> list[SearchResult]:
    hits = retriever.search(query, mode, RESULT_TOP_K)
    return [
        SearchResult(
            document_id=h.document_id,
            original_filename=h.original_filename,
            page_number=h.page_number if h.page_number is not None else 1,
            chunk_index=h.chunk_index if h.chunk_index is not None else 0,
            chunk_text=h.chunk_text,
            score=h.score,
        )
        for h in hits
    ]
