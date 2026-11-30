"""Retrieval stage: VectorStore and Retriever Protocols with their value types (design §3.4)."""

from __future__ import annotations

import logging
import math
import threading
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.core.errors import SearchUnavailableError

logger = logging.getLogger(__name__)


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
    chunk_index: int | None = None
    original_filename: str | None = None

    @property
    def chunk_text(self) -> str:
        return self.text


@runtime_checkable
class VectorStore(Protocol):
    def upsert(self, points: list[VectorPoint]) -> None: ...

    def search(
        self,
        vector: list[float],
        top_k: int,
        timeout_s: float,
        *,
        document_id: str | None = None,
        exclude_document_ids: Iterable[str] | None = None,
        document_type: str | None = None,
    ) -> list[VectorHit]: ...

    def delete_document(self, document_id: str) -> None: ...

    def set_document_type(self, document_id: str, document_type: str) -> None: ...


class VectorStoreError(SearchUnavailableError):
    """The vector store is unavailable, timed out or rejected a call (maps to SEARCH_UNAVAILABLE, 503)."""

    default_message = "The vector store is unavailable."


POINT_NAMESPACE = uuid.UUID("6f1d3c52-7a0e-5b64-9d1f-0c2a4e8b7d31")


def point_id(document_id: str, chunk_index: int) -> str:
    """Deterministic point id so re-indexing a chunk overwrites instead of duplicating."""
    return str(uuid.uuid5(POINT_NAMESPACE, f"{document_id}:{chunk_index}"))


def _qdrant_id(raw_id: str) -> str:
    try:
        return str(uuid.UUID(str(raw_id)))
    except ValueError:
        return str(uuid.uuid5(POINT_NAMESPACE, str(raw_id)))


class QdrantVectorStore:
    """`VectorStore` over a ``qdrant_client.QdrantClient`` (embedded local mode by default, D-26).

    The collection is created lazily on first use with cosine distance and ``dim``
    (an int or a zero-argument callable, e.g. ``lambda: embedder.dim``).
    """

    def __init__(self, client: Any, collection: str, dim: int | Callable[[], int]) -> None:
        self._client = client
        self._collection = collection
        self._dim = dim
        self._ready = False
        self._lock = threading.Lock()

    # -- helpers ---------------------------------------------------------------
    def _wrap(self, op: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except VectorStoreError:
            raise
        except Exception as exc:
            logger.warning("vector store %s failed: %s", op, exc)
            raise VectorStoreError() from exc

    def ensure_collection(self) -> None:
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return

            def create() -> None:
                from qdrant_client import models

                if not self._client.collection_exists(self._collection):
                    dim = self._dim() if callable(self._dim) else self._dim
                    self._client.create_collection(
                        self._collection,
                        vectors_config=models.VectorParams(size=int(dim), distance=models.Distance.COSINE),
                    )

            self._wrap("create_collection", create)
            self._ready = True

    @staticmethod
    def _doc_filter(document_id: str) -> Any:
        from qdrant_client import models

        return models.Filter(
            must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
        )

    # -- VectorStore -----------------------------------------------------------
    def upsert(self, points: list[VectorPoint]) -> None:
        if not points:
            return
        self.ensure_collection()

        def run() -> None:
            from qdrant_client import models

            self._client.upsert(
                self._collection,
                points=[
                    models.PointStruct(id=_qdrant_id(p.id), vector=list(p.vector), payload=dict(p.payload))
                    for p in points
                ],
                wait=True,
            )

        self._wrap("upsert", run)

    def search(
        self,
        vector: list[float],
        top_k: int,
        timeout_s: float,
        *,
        document_id: str | None = None,
        exclude_document_ids: Iterable[str] | None = None,
        document_type: str | None = None,
    ) -> list[VectorHit]:
        self.ensure_collection()

        def run() -> list[VectorHit]:
            from qdrant_client import models

            must: list[Any] = []
            if document_id is not None:
                must.append(models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id)))
            if document_type is not None:
                must.append(models.FieldCondition(key="document_type", match=models.MatchValue(value=document_type)))
            excluded = sorted(set(exclude_document_ids or ()))
            must_not = [models.FieldCondition(key="document_id", match=models.MatchAny(any=excluded))] if excluded else []
            flt = models.Filter(must=must or None, must_not=must_not or None) if (must or must_not) else None
            response = self._client.query_points(
                self._collection,
                query=list(vector),
                limit=top_k,
                query_filter=flt,
                with_payload=True,
                timeout=max(1, math.ceil(timeout_s)),
            )
            return [VectorHit(str(p.id), float(p.score), dict(p.payload or {})) for p in response.points]

        hits = self._wrap("search", run)
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits

    def delete_document(self, document_id: str) -> None:
        self.ensure_collection()

        def run() -> None:
            from qdrant_client import models

            self._client.delete(
                self._collection,
                points_selector=models.FilterSelector(filter=self._doc_filter(document_id)),
                wait=True,
            )

        self._wrap("delete", run)

    def set_document_type(self, document_id: str, document_type: str) -> None:
        self.ensure_collection()
        self._wrap(
            "set_payload",
            lambda: self._client.set_payload(
                self._collection,
                payload={"document_type": document_type},
                points=self._doc_filter(document_id),
                wait=True,
            ),
        )

    def health(self) -> bool:
        """True when the store answers; never raises."""
        try:
            self._client.get_collections()
            return True
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:  # noqa: BLE001
            logger.debug("vector client close failed", exc_info=True)


@runtime_checkable
class Retriever(Protocol):
    def search(self, query: str, mode: str, top_k: int) -> list[SearchHit]: ...


# -- Keyword (FTS5) retrieval (task 37.5, Req 10.1, 10.9, 10.11) -----------------

import re  # noqa: E402

from sqlalchemy import text as _sql_text  # noqa: E402

FTS_MAX_TOKENS = 32
KEYWORD_TOP_K = 50
_WORD_RE = re.compile(r"\w+")


def fts_query(user_query: str) -> str | None:
    """Build a safe FTS5 MATCH expression: up to 32 ``\\w+`` tokens, each quoted, joined with OR.

    Returns None when the query holds no tokens. Quoting makes AND/OR/NOT/NEAR, ``*``, ``^``, ``:``,
    parentheses and hyphens plain terms, so user text never changes the query structure.
    """
    tokens = _WORD_RE.findall(user_query or "")[:FTS_MAX_TOKENS]
    if not tokens:
        return None
    return " OR ".join(f'"{t}"' for t in tokens)


@dataclass(frozen=True)
class KeywordHit:
    chunk_id: int
    document_id: str
    page_number: int | None
    chunk_index: int
    chunk_text: str
    bm25: float  # raw FTS5 bm25(): negative, lower is better
    score: float  # -bm25: higher is better


def keyword_search(conn: Any, user_query: str, top_k: int = KEYWORD_TOP_K) -> list[KeywordHit]:
    """BM25 search over ``chunks_fts``. Reads only ``document_chunks`` and ``chunks_fts``.

    Never consults ``index_status``, the Vector_Store or the Embedding_Model (Req 10.11).
    """
    match = fts_query(user_query)
    if match is None:
        return []
    rows = conn.execute(
        _sql_text(
            "SELECT c.id, c.document_id, c.page_number, c.chunk_index, c.chunk_text, bm25(chunks_fts) AS rank "
            "FROM chunks_fts JOIN document_chunks c ON c.id = chunks_fts.rowid "
            "WHERE chunks_fts MATCH :q ORDER BY rank ASC, c.id ASC LIMIT :k"
        ),
        {"q": match, "k": int(top_k)},
    ).fetchall()
    return [
        KeywordHit(int(r[0]), r[1], r[2], int(r[3]), r[4], float(r[5]), -float(r[5]))
        for r in rows
    ]


class KeywordIndex:
    """Keyword retriever bound to a SQLAlchemy engine."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    @property
    def engine(self) -> Any:
        return self._engine

    def search(self, query: str, top_k: int = KEYWORD_TOP_K) -> list[KeywordHit]:
        with self._engine.connect() as conn:
            return keyword_search(conn, query, top_k)


# -- Scoring (task 40.1, Req 10.3, design 10.3/10.4) -------------------------------

SEMANTIC_TOP_K = 50
RESULT_TOP_K = 10
HYBRID_KEYWORD_WEIGHT = 0.5
HYBRID_SEMANTIC_WEIGHT = 0.5

ChunkKey = tuple[str, int]  # (document_id, chunk_index): chunk identity


def semantic_score(cosine: float) -> float:
    """Rescale cosine similarity from [-1, 1] to [0, 1], clamped (NaN becomes 0)."""
    if cosine != cosine:
        return 0.0
    return min(1.0, max(0.0, (cosine + 1.0) / 2.0))


def keyword_scores(bm25_by_key: dict[ChunkKey, float]) -> dict[ChunkKey, float]:
    """Turn raw bm25 (negative, lower is better) into higher-is-better, min-max normalised to [0, 1].

    A single candidate, or candidates with equal scores, all get 1.0.
    """
    if not bm25_by_key:
        return {}
    raw = {k: -float(v) for k, v in bm25_by_key.items()}
    lo, hi = min(raw.values()), max(raw.values())
    if hi == lo:
        return {k: 1.0 for k in raw}
    span = hi - lo
    return {k: min(1.0, max(0.0, (v - lo) / span)) for k, v in raw.items()}


def rank_scores(scores: dict[ChunkKey, float], top_k: int = RESULT_TOP_K) -> list[tuple[ChunkKey, float]]:
    """Sort by score descending, ties by (document_id, chunk_index) ascending; keep top_k."""
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
    return ordered[: max(0, int(top_k))]


def hybrid_scores(
    keyword_norm: dict[ChunkKey, float], semantic_norm: dict[ChunkKey, float]
) -> dict[ChunkKey, float]:
    """Merge by chunk identity: 0.5 * keyword + 0.5 * semantic, with 0 for a retriever that lacks the chunk."""
    return {
        k: HYBRID_KEYWORD_WEIGHT * keyword_norm.get(k, 0.0) + HYBRID_SEMANTIC_WEIGHT * semantic_norm.get(k, 0.0)
        for k in keyword_norm.keys() | semantic_norm.keys()
    }


# -- HybridRetriever (task 40.2, Req 10.1-10.4, 10.7, 10.8, 10.11, 10.12) ------------

import concurrent.futures as _futures  # noqa: E402

SEARCH_MODES = ("keyword", "semantic", "hybrid")


class HybridRetriever:
    """Serves keyword, semantic and hybrid search (the `Retriever` Protocol).

    Keyword mode reads SQLite only. Semantic and hybrid modes exclude Documents with
    ``index_status='failed'`` from the vector search; hybrid still returns their keyword hits with a
    semantic component of 0. A vector store or embedder error, or a timeout, raises
    `VectorStoreError` (SEARCH_UNAVAILABLE, 503) and never returns partial results.
    """

    def __init__(
        self,
        keyword: KeywordIndex,
        vectors: VectorStore,
        embedder: Any,
        *,
        timeout_s: float = 5,
        engine: Any | None = None,
    ) -> None:
        self._keyword = keyword
        self._vectors = vectors
        self._embedder = embedder
        self._timeout_s = timeout_s
        self._engine = engine if engine is not None else keyword.engine

    # -- SQLite lookups --------------------------------------------------------
    def _failed_document_ids(self) -> list[str]:
        with self._engine.connect() as conn:
            rows = conn.execute(_sql_text("SELECT id FROM documents WHERE index_status = 'failed'")).fetchall()
        return [r[0] for r in rows]

    def _filenames(self, ids: set[str]) -> dict[str, str]:
        names: dict[str, str] = {}
        if not ids:
            return names
        with self._engine.connect() as conn:
            for doc_id in ids:
                row = conn.execute(
                    _sql_text("SELECT original_filename FROM documents WHERE id = :i"), {"i": doc_id}
                ).fetchone()
                if row is not None:
                    names[doc_id] = row[0]
        return names

    # -- vector search with a hard timeout --------------------------------------
    def _semantic(self, query: str) -> dict[ChunkKey, VectorHit]:
        excluded = self._failed_document_ids()

        def run() -> list[VectorHit]:
            vector = self._embedder.embed([query])[0]
            return self._vectors.search(
                vector, SEMANTIC_TOP_K, self._timeout_s, exclude_document_ids=excluded or None
            )

        pool = _futures.ThreadPoolExecutor(max_workers=1)
        try:
            hits = pool.submit(run).result(timeout=self._timeout_s)
        except VectorStoreError:
            raise
        except _futures.TimeoutError as exc:
            logger.warning("semantic search timed out after %ss", self._timeout_s)
            raise VectorStoreError() from exc
        except Exception as exc:  # noqa: BLE001
            logger.warning("semantic search failed: %s", exc)
            raise VectorStoreError() from exc
        finally:
            pool.shutdown(wait=False)
        out: dict[ChunkKey, VectorHit] = {}
        for h in hits:
            doc_id = h.payload.get("document_id")
            idx = h.payload.get("chunk_index")
            if doc_id is None or idx is None:
                continue
            out[(str(doc_id), int(idx))] = h
        return out

    # -- Retriever ---------------------------------------------------------------
    def search(self, query: str, mode: str, top_k: int = RESULT_TOP_K) -> list[SearchHit]:
        if mode not in SEARCH_MODES:
            raise ValueError(f"unknown search mode: {mode!r}")
        if not (query or "").strip():
            return []
        kw_hits: dict[ChunkKey, KeywordHit] = {}
        if mode in ("keyword", "hybrid"):
            kw_hits = {(h.document_id, h.chunk_index): h for h in self._keyword.search(query, KEYWORD_TOP_K)}
        sem_hits: dict[ChunkKey, VectorHit] = {}
        if mode in ("semantic", "hybrid"):
            sem_hits = self._semantic(query)

        kw_norm = keyword_scores({k: h.bm25 for k, h in kw_hits.items()})
        sem_norm = {k: semantic_score(h.score) for k, h in sem_hits.items()}
        if mode == "keyword":
            scores = kw_norm
        elif mode == "semantic":
            scores = sem_norm
        else:
            scores = hybrid_scores(kw_norm, sem_norm)
        ranked = rank_scores(scores, top_k)
        names = self._filenames({k[0] for k, _ in ranked})
        results: list[SearchHit] = []
        for key, score in ranked:
            kw = kw_hits.get(key)
            if kw is not None:
                text, page, chunk_id, dtype = kw.chunk_text, kw.page_number, str(kw.chunk_id), None
            else:
                payload = sem_hits[key].payload
                text, page, chunk_id = payload.get("chunk_text", ""), payload.get("page_number"), None
                dtype = payload.get("document_type")
            results.append(
                SearchHit(
                    document_id=key[0], chunk_id=chunk_id, text=text, score=score, page_number=page,
                    document_type=dtype, chunk_index=key[1], original_filename=names.get(key[0]),
                )
            )
        return results
