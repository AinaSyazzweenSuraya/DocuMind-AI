"""Indexer re-index semantics (task 38.3): replace atomically, preserve on pre-COMMIT failure,
keep new chunks and mark failed on post-COMMIT failure, reconcile stale vectors on retry.

Requirements: 9.8, 9.9
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app.repositories import document_chunks_repo, documents_repo, ocr_results_repo
from app.services.ai.embed import EmbeddingError
from app.services.ai.retrieve import VectorStoreError
from app.services.indexing_service import Indexer, IndexingError
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore

OLD = "Old invoice text about apples."
NEW = "Brand new content about oranges."


def _seed(db, body=OLD):  # noqa: ANN001
    with db.session_factory() as s:
        documents_repo.create(
            s, original_filename="a.pdf", file_path="p/a.pdf", file_hash="h1",
            mime_type="application/pdf", file_size=1, id="doc-1",
        )
        ocr_results_repo.upsert_page(
            s, document_id="doc-1", page_number=1, ocr_engine="fake", status="completed", extracted_text=body
        )
        s.commit()


def _set_text(db, body):  # noqa: ANN001
    with db.session_factory() as s:
        ocr_results_repo.upsert_page(
            s, document_id="doc-1", page_number=1, ocr_engine="fake", status="completed", extracted_text=body
        )
        s.commit()


def _state(db, store):  # noqa: ANN001
    with db.session_factory() as s:
        chunks = [c.chunk_text for c in document_chunks_repo.list_by_document(s, "doc-1")]
        status = documents_repo.get(s, "doc-1").index_status
    with db.engine.connect() as c:
        fts = c.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()
        hits = c.execute(text("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'oranges'")).scalar()
    vec = sorted(p.payload["chunk_text"] for p in store.points.values())
    return chunks, fts, hits, vec, status


def _indexed_old():
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore()
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    return db, store


def test_successful_reindex_leaves_nothing_from_previous_run():
    db, store = _indexed_old()
    _set_text(db, NEW)
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    chunks, fts, hits, vec, status = _state(db, store)
    assert chunks == [NEW] and fts == 1 and hits == 1 and vec == [NEW] and status == "indexed"


def test_failure_before_commit_preserves_previous_index(monkeypatch):
    db, store = _indexed_old()
    before = _state(db, store)
    _set_text(db, NEW)
    real = document_chunks_repo.replace_chunks

    def boom(session, document_id, chunks):  # noqa: ANN001
        real(session, document_id, chunks)  # partial work inside the transaction, then fail
        raise RuntimeError("sqlite exploded")

    monkeypatch.setattr(document_chunks_repo, "replace_chunks", boom)
    embedder = FakeEmbedder()
    with pytest.raises(IndexingError) as ei:
        Indexer(db.session_factory, embedder, store, max_chars=500).index_document("doc-1")
    assert ei.value.phase == "sqlite"
    assert _state(db, store) == before
    assert embedder.calls == []


@pytest.mark.parametrize("which", ["embedding", "vector_store"])
def test_failure_after_commit_keeps_new_chunks_and_marks_failed_then_retry_reconciles(which):
    db, store = _indexed_old()
    _set_text(db, NEW)
    if which == "embedding":
        bad = Indexer(db.session_factory, FakeEmbedder(fail_with=EmbeddingError("down")), store, max_chars=500)
    else:
        bad_store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down"))
        bad_store.points = dict(store.points)  # old vectors remain, possibly stale
        bad = Indexer(db.session_factory, FakeEmbedder(), bad_store, max_chars=500)
        store = bad_store
    with pytest.raises(IndexingError) as ei:
        bad.index_document("doc-1")
    assert ei.value.phase == which
    chunks, fts, hits, vec, status = _state(db, store)
    assert chunks == [NEW] and fts == 1 and hits == 1 and status == "failed"
    assert vec == [OLD]  # stale vectors until retry

    store.fail_with = None
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    chunks, fts, hits, vec, status = _state(db, store)
    assert chunks == [NEW] and fts == 1 and vec == [NEW] and status == "indexed"
    assert len(store.points) == 1
