"""Indexer, happy path (task 38.1; Req 9.1-9.5; design 9.4).
Fixed write order, reading OCR text only:
1. chunk the completed pages in memory;
2. ONE SQLite transaction replaces ``document_chunks`` (FTS rows follow via triggers), then COMMIT;
3. embed one vector per chunk (only after the commit);
4. delete the document's vectors, then upsert one point per chunk (deterministic ids);
5. set ``index_status='indexed'`` last, only after the upsert succeeded.
Failure handling (task 38.2; Req 9.2, 9.6, 9.7, 9.9, 10.11, 10.12):
- chunking or SQLite failure before COMMIT: rollback, previous chunks/FTS/vectors and index_status unchanged, `IndexingError`;
- embedding (`EmbeddingError`) or vector store (`VectorStoreError`) failure after COMMIT: chunks stay,
  `index_status='failed'` is recorded and `IndexingError` is raised (the stage executor retries; a retry
  re-runs the whole fixed order and so reconciles vectors);
- empty OCR text: zero chunks, `index_status='failed'`, vectors untouched, outcome `no_text` (no error).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
from sqlalchemy.orm import Session
from app.repositories import document_chunks_repo, documents_repo, ocr_results_repo
from app.services import chunking
from app.services.ai.embed import Embedder, EmbeddingError
from app.services.ai.retrieve import VectorPoint, VectorStore, VectorStoreError, point_id
UNCLASSIFIED = "unclassified"
NO_TEXT_NOTE = "no text available"

class IndexingError(Exception):
    """Technical indexing failure. ``phase`` is chunking, sqlite, embedding or vector_store."""
    def __init__(self, phase: str, message: str) -> None:
        super().__init__(f"indexing failed ({phase}): {message}")
        self.phase = phase

@dataclass(frozen=True)
class IndexOutcome:
    chunks: int
    note: str | None = None  # "no text available" for empty OCR text (not an error)

class Indexer:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        embedder: Embedder,
        vector_store: VectorStore,
        *,
        max_chars: int | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._embedder = embedder
        self._vector_store = vector_store
        self._max_chars = max_chars
    def index_document(self, document_id: str, reuse_chunks: bool = False) -> int:
        """Index the document's OCR text; return the number of chunks written."""
        return self.index_document_outcome(document_id, reuse_chunks=reuse_chunks).chunks
    def _mark_failed(self, document_id: str) -> None:
        try:
            with self._session_factory() as session:
                documents_repo.set_index_status(session, document_id, "failed")
                session.commit()
        except Exception as exc:  # noqa: BLE001 - never mask the original indexing error
            raise IndexingError("sqlite", f"could not record index_status=failed: {exc}") from exc
    def index_document_outcome(self, document_id: str, reuse_chunks: bool = False) -> IndexOutcome:
        # Retry at indexing (Req 9.11): reuse the stored chunks (rows and ids untouched); chunk from OCR text
        # only when none are stored.
        stored: list[dict] | None = None
        # (1) chunk in memory (OCR text of completed pages only)
        with self._session_factory() as session:
            doc = documents_repo.get(session, document_id)
            if doc is None:
                raise LookupError(f"document {document_id} not found")
            document_type = doc.document_type or UNCLASSIFIED
            if reuse_chunks:
                stored = [
                    {"page_number": c.page_number, "chunk_text": c.chunk_text, "chunk_index": c.chunk_index}
                    for c in document_chunks_repo.list_by_document(session, document_id)
                ] or None
            pages = [
                (r.page_number, r.extracted_text)
                for r in ocr_results_repo.list_by_document(session, document_id)
                if r.status == "completed"
            ]
        try:
            chunks = stored if stored is not None else chunking.chunk_pages(pages, self._max_chars)
        except Exception as exc:  # noqa: BLE001
            raise IndexingError("chunking", str(exc)) from exc
        # (2) one SQLite transaction (chunks + FTS via triggers), committed before any embedding;
        # skipped when the stored chunks are reused
        try:
            with self._session_factory() as session:
                try:
                    if stored is None:
                        # pysqlite opens no transaction before a SAVEPOINT, so releasing the repo's savepoint
                        # would commit early; open the real transaction first (Req 9.9).
                        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                        document_chunks_repo.replace_chunks(session, document_id, chunks)
                    session.commit()
                except Exception:
                    session.rollback()
                    raise
        except Exception as exc:  # noqa: BLE001
            raise IndexingError("sqlite", str(exc)) from exc
        # Empty OCR text (Req 9.2): zero chunks, no embedding, vectors untouched, status failed, not an error.
        if not chunks:
            self._mark_failed(document_id)
            return IndexOutcome(0, NO_TEXT_NOTE)
        # (3) embeddings: any failure writes no vector; committed chunks are retained (Req 9.7)
        try:
            vectors = self._embedder.embed([c["chunk_text"] for c in chunks])
            if len(vectors) != len(chunks):
                raise EmbeddingError(f"expected {len(chunks)} vectors, got {len(vectors)}")
        except EmbeddingError as exc:
            self._mark_failed(document_id)
            raise IndexingError("embedding", str(exc)) from exc
        # (4) vector store: drop old points, upsert new ones. A failure leaves index_status='failed'
        # so a retry (which redoes steps 1-5) reconciles any stale or missing vectors (Req 9.6, 9.9).
        try:
            self._vector_store.delete_document(document_id)
            self._vector_store.upsert(
                [
                    VectorPoint(
                        id=point_id(document_id, c["chunk_index"]),
                        vector=vec,
                        payload={
                            "document_id": document_id,
                            "page_number": c["page_number"],
                            "chunk_index": c["chunk_index"],
                            "document_type": document_type,
                            "chunk_text": c["chunk_text"],
                        },
                    )
                    for c, vec in zip(chunks, vectors)
                ]
            )
        except VectorStoreError as exc:
            self._mark_failed(document_id)
            raise IndexingError("vector_store", str(exc)) from exc
        # (5) index_status last
        with self._session_factory() as session:
            documents_repo.set_index_status(session, document_id, "indexed")
            session.commit()
        return IndexOutcome(len(chunks))