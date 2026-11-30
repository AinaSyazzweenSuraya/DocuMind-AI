"""Phase 5 recovery scenarios (task 39.8; design 23; Req 23.14, 9.6, 9.7, 9.11, 10.11, 10.12, 23.12).

Scenario 5 (indexing failure from an embedding error or a down vector store, after 3 attempts, then Retry once
the store recovers), a vector store that goes down during search, and an empty-text Document. Every case asserts
status and fields and that each observed ``audit_log`` transition is an edge of ``TRANSITIONS``.

Detailed coverage elsewhere: test_indexing_stage.py, test_indexing_retry.py, tests/api/test_search_endpoint.py.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app.services.ai.embed import EmbeddingError
from app.services.ai.retrieve import HybridRetriever, KeywordIndex, VectorPoint, VectorStoreError, point_id
from tests.fixtures.fakes import FakeEmbedder, FakeOcrEngine, InMemoryVectorStore, make_pdf_bytes
from tests.integration.test_indexing_stage import _chunks, _doc, _indexer, _run
from tests.integration.test_indexing_retry import _retry
from tests.integration.test_pipeline import _snap, _upload
from tests.integration.test_recovery_scenarios_phase3 import _assert_transitions_valid


def _fts_count(db, doc_id):
    with db.engine.connect() as conn:
        return conn.execute(
            text("SELECT count(*) FROM chunks_fts WHERE rowid IN (SELECT id FROM document_chunks WHERE document_id=:d)"),
            {"d": doc_id},
        ).scalar()


def _retriever(db, store, embedder):
    return HybridRetriever(KeywordIndex(db.engine), store, embedder, timeout_s=5)


# ---- 5: indexing failure after retries, keyword search still works, then Retry ---------------------------------

@pytest.mark.parametrize("kind", ["embedding", "qdrant"])
def test_5_indexing_failure_keeps_chunks_searchable_by_keyword_then_retry_recovers(test_db, tmp_path, kind):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    embedder = FakeEmbedder(fail_with=EmbeddingError("model offline") if kind == "embedding" else None)
    store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down") if kind == "qdrant" else None)
    indexer, _, _ = _indexer(test_db, embedder, store)
    engine = FakeOcrEngine(default_text="hello world")
    _run(test_db, tmp_path, job_id, engine, indexer)

    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.index_status) == ("FAILED", "indexing", "failed")
    assert j.status == "failed" and j.stage_progress["indexing"]["attempts"] == 3
    stored = _chunks(test_db, doc_id)
    assert stored and _fts_count(test_db, doc_id) == len(stored)
    assert store.points == {}

    # keyword search still returns the chunks; the failed Document is excluded from the vector search
    store.fail_with, embedder.fail_with = None, None
    store.upsert([VectorPoint(point_id(doc_id, i), embedder.embed([t])[0],
                              {"document_id": doc_id, "chunk_index": i, "page_number": 1, "chunk_text": t})
                  for i, t in stored])
    retriever = _retriever(test_db, store, embedder)
    assert {h.document_id for h in retriever.search("hello", "keyword", 10)} == {doc_id}
    assert retriever.search("hello", "semantic", 10) == []
    assert {h.document_id for h in retriever.search("hello", "hybrid", 10)} == {doc_id}  # keyword part only
    store.points.clear()

    # Retry after the dependency recovers reuses the chunks and ends in a non-failed state
    ocr_calls = len(engine.calls)
    _run(test_db, tmp_path, _retry(test_db, doc_id), engine, indexer)
    d = _doc(test_db, doc_id)
    assert (d.status, d.index_status, d.failed_stage) == ("NEEDS_REVIEW", "indexed", None)
    assert d.status in ("COMPLETED", "NEEDS_REVIEW")
    assert _chunks(test_db, doc_id) == stored and len(store.points) == len(stored)
    assert len(engine.calls) == ocr_calls
    assert ("PROCESSING", "FAILED") in _assert_transitions_valid(test_db.session_factory, doc_id)
    assert {h.document_id for h in retriever.search("hello", "semantic", 10)} == {doc_id}


# ---- vector store down during search ---------------------------------------------------------------------------

def test_vector_store_down_during_search_is_unavailable_but_keyword_works(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    indexer, embedder, store = _indexer(test_db)
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text="hello world"), indexer)
    assert _doc(test_db, doc_id).index_status == "indexed"
    retriever = _retriever(test_db, store, embedder)
    assert retriever.search("hello", "semantic", 10)

    store.fail_with = VectorStoreError("qdrant down")
    for mode in ("semantic", "hybrid"):
        with pytest.raises(VectorStoreError):
            retriever.search("hello", mode, 10)  # no partial results
    assert [h.document_id for h in retriever.search("hello", "keyword", 10)] == [doc_id]
    d = _doc(test_db, doc_id)
    assert (d.status, d.index_status, d.failed_stage) == ("NEEDS_REVIEW", "indexed", None)  # search changes nothing
    _assert_transitions_valid(test_db.session_factory, doc_id)


# ---- empty text ------------------------------------------------------------------------------------------------

def test_empty_text_document_needs_review_with_failed_index_and_no_failed_stage(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    indexer, embedder, store = _indexer(test_db)
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text=""), indexer)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.index_status) == ("NEEDS_REVIEW", "empty_text", "failed")
    assert d.failed_stage is None and d.last_error is None and j.status == "succeeded"
    assert _chunks(test_db, doc_id) == [] and embedder.calls == [] and store.points == {}
    seen = _assert_transitions_valid(test_db.session_factory, doc_id)
    assert ("PROCESSING", "NEEDS_REVIEW") in seen and not any(new == "FAILED" for _, new in seen)
    retriever = _retriever(test_db, store, embedder)
    assert all(retriever.search("hello", m, 10) == [] for m in ("keyword", "semantic", "hybrid"))
