"""HybridRetriever modes and index-status rules (task 40.2). Requirements: 10.1-10.4, 10.7, 10.8, 10.11, 10.12"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import text

from app.services.ai.retrieve import HybridRetriever, KeywordIndex, VectorPoint, VectorStoreError, point_id
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore
from tests.integration.test_chunks_fts import _chunk
from tests.integration.test_schema_wide import _insert_document

TEXTS = {("doc-1", 0): "invoice total due", ("doc-1", 1): "shipping address zurich", ("doc-2", 0): "invoice failed index"}


def _setup(*, fail_doc2: bool = True):
    from tests.fixtures.db import new_test_db

    db = new_test_db()
    emb = FakeEmbedder()
    store = InMemoryVectorStore()
    with db.engine.begin() as c:
        _insert_document(c, "doc-1", "h-1")
        _insert_document(c, "doc-2", "h-2")
        if fail_doc2:
            c.execute(text("UPDATE documents SET index_status='failed' WHERE id='doc-2'"))
        for (doc, idx), body in TEXTS.items():
            _chunk(c, doc, idx, body)
    for (doc, idx), body in TEXTS.items():
        store.upsert([VectorPoint(point_id(doc, idx), emb.embed([body])[0],
                                  {"document_id": doc, "page_number": 1, "chunk_index": idx, "chunk_text": body})])
    return db, store, emb, HybridRetriever(KeywordIndex(db.engine), store, emb, timeout_s=0.3)


def test_keyword_mode_fields_and_no_vector_calls():
    db, store, emb, r = _setup()
    store.fail_with = RuntimeError("down")
    emb.calls.clear()
    hits = r.search("invoice", "keyword", 10)
    assert {h.document_id for h in hits} == {"doc-1", "doc-2"}
    h = hits[0]
    assert (h.original_filename, h.page_number, h.chunk_text) == ("a.pdf", 1, TEXTS[(h.document_id, h.chunk_index)])
    assert 0.0 <= h.score <= 1.0 and emb.calls == []
    assert hits == HybridRetriever(KeywordIndex(db.engine), InMemoryVectorStore(), emb).search("invoice", "keyword", 10)


def test_semantic_excludes_failed_documents():
    _, _, _, r = _setup()
    hits = r.search("invoice total due", "semantic", 10)
    assert hits[0].chunk_index == 0 and hits[0].document_id == "doc-1" and hits[0].score == pytest.approx(1.0)
    assert {h.document_id for h in hits} == {"doc-1"}


def test_hybrid_failed_document_only_via_keyword():
    _, _, _, r = _setup()
    hits = {(h.document_id, h.chunk_index): h for h in r.search("invoice total due", "hybrid", 10)}
    assert ("doc-2", 0) in hits
    assert hits[("doc-2", 0)].score <= 0.5  # semantic component is 0
    assert hits[("doc-1", 0)].score > hits[("doc-2", 0)].score


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_store_failure_and_timeout_give_search_unavailable(mode):
    _, store, _, r = _setup()
    store.fail_with = RuntimeError("down")
    with pytest.raises(VectorStoreError) as e:
        r.search("invoice", mode, 10)
    assert e.value.code == "SEARCH_UNAVAILABLE" and e.value.status == 503

    class Slow(InMemoryVectorStore):
        def search(self, *a, **k):
            time.sleep(1)
            return []

    slow = HybridRetriever(r._keyword, Slow(), FakeEmbedder(), timeout_s=0.1)
    with pytest.raises(VectorStoreError):
        slow.search("invoice", mode, 10)


def test_no_match_returns_empty_list():
    _, _, _, r = _setup()
    assert r.search("zzzznomatch", "keyword", 10) == []
    empty = HybridRetriever(r._keyword, InMemoryVectorStore(), FakeEmbedder())
    assert empty.search("zzzznomatch", "hybrid", 10) == []
    assert empty.search("zzzznomatch", "semantic", 10) == []
