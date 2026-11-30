"""Indexer failure handling (task 38.2): one test per row of the design 9.4 failure table.

Requirements: 9.2, 9.6, 9.7, 9.9, 10.11, 10.12
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app.repositories import document_chunks_repo, documents_repo
from app.services import indexing_service
from app.services.ai.embed import EmbeddingError
from app.services.ai.retrieve import VectorStoreError, keyword_search
from app.services.indexing_service import NO_TEXT_NOTE, Indexer, IndexingError
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore
from tests.integration.test_indexing_service import PAGE1, _fts_count, _seed


def _state(db, store):  # noqa: ANN001
    with db.session_factory() as s:
        doc = documents_repo.get(s, "doc-1")
        n = len(document_chunks_repo.list_by_document(s, "doc-1"))
        status = doc.index_status
    return n, _fts_count(db), len(store.points), status


def _keyword_hits(db, q="invoice"):  # noqa: ANN001
    with db.engine.connect() as c:
        return keyword_search(c, q)


def test_empty_text_zero_chunks_status_failed_vectors_untouched():
    db = new_test_db()
    _seed(db, pages=((1, ""),))
    store, emb = InMemoryVectorStore(), FakeEmbedder()
    out = Indexer(db.session_factory, emb, store, max_chars=500).index_document_outcome("doc-1")
    assert out.chunks == 0 and out.note == NO_TEXT_NOTE
    assert emb.calls == []
    assert _state(db, store) == (0, 0, 0, "failed")


def test_chunking_error_leaves_previous_index_unchanged():
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore()
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    before = _state(db, store)
    with pytest.raises(IndexingError) as ei:
        Indexer(db.session_factory, FakeEmbedder(), store, max_chars=0).index_document("doc-1")
    assert ei.value.phase == "chunking"
    assert _state(db, store) == before and before[3] == "indexed"
    assert _keyword_hits(db)


def test_sqlite_error_rolls_back_and_keeps_previous_index(monkeypatch):
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore()
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    before = _state(db, store)

    def boom(session, document_id, chunks):  # noqa: ANN001
        document_chunks_repo.delete_by_document(session, document_id)  # partial work must be rolled back
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(indexing_service.document_chunks_repo, "replace_chunks", boom)
    emb = FakeEmbedder()
    with pytest.raises(IndexingError) as ei:
        Indexer(db.session_factory, emb, store, max_chars=500).index_document("doc-1")
    assert ei.value.phase == "sqlite"
    assert emb.calls == []
    assert _state(db, store) == before
    assert _keyword_hits(db)


def test_embedding_error_keeps_chunks_writes_no_vector_and_marks_failed():
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore()
    indexer = Indexer(db.session_factory, FakeEmbedder(fail_with=EmbeddingError("encode failed")), store, max_chars=500)
    with pytest.raises(IndexingError) as ei:
        indexer.index_document("doc-1")
    assert ei.value.phase == "embedding"
    assert _state(db, store) == (2, 2, 0, "failed")
    assert _keyword_hits(db)


@pytest.mark.parametrize("phase_call", ["down", "reject_upsert"])
def test_vector_store_failure_keeps_chunks_and_marks_failed(phase_call):
    db = new_test_db()
    _seed(db)
    if phase_call == "down":
        store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant unavailable"))
    else:
        class RejectingStore(InMemoryVectorStore):
            def upsert(self, points):  # noqa: ANN001
                raise VectorStoreError("write rejected")

        store = RejectingStore()
    with pytest.raises(IndexingError) as ei:
        Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    assert ei.value.phase == "vector_store"
    assert _state(db, store) == (2, 2, 0, "failed")
    assert _keyword_hits(db)


def test_retry_after_vector_failure_reconciles():
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore(fail_with=VectorStoreError("down"))
    indexer = Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500)
    with pytest.raises(IndexingError):
        indexer.index_document("doc-1")
    store.fail_with = None
    assert indexer.index_document("doc-1") == 2
    assert _state(db, store) == (2, 2, 2, "indexed")


def test_failed_vector_write_after_changed_chunks_leaves_failed_and_old_vectors():
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore()
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    with db.session_factory() as s:  # OCR text changes, so the re-index produces different chunks
        from app.repositories import ocr_results_repo

        ocr_results_repo.upsert_page(
            s, document_id="doc-1", page_number=1, ocr_engine="fake", status="completed",
            extracted_text="Completely different invoice words.",
        )
        s.commit()
    store.fail_with = VectorStoreError("down")
    with pytest.raises(IndexingError):
        Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500).index_document("doc-1")
    with db.session_factory() as s:
        texts = [c.chunk_text for c in document_chunks_repo.list_by_document(s, "doc-1")]
        assert documents_repo.get(s, "doc-1").index_status == "failed"
    assert any("Completely different" in t for t in texts) and PAGE1 not in texts
