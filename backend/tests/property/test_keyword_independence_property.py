"""Property 53 (task 40.7): keyword search ignores vectors and index status; semantic/hybrid exclude failed docs."""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import text

from app.services.ai.retrieve import HybridRetriever, KeywordIndex, VectorPoint, VectorStoreError, point_id
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore
from tests.integration.test_chunks_fts import _chunk
from tests.integration.test_schema_wide import _insert_document

pytestmark = pytest.mark.property

_WORDS = ["invoice", "receipt", "contract", "total", "zurich", "coffee"]
_STATUSES = ["not_indexed", "indexed", "failed"]

_chunk_text = st.lists(st.sampled_from(_WORDS), min_size=1, max_size=4).map(" ".join)
_doc = st.fixed_dictionaries({
    "status": st.sampled_from(_STATUSES),
    "chunks": st.lists(st.tuples(_chunk_text, st.booleans()), min_size=1, max_size=3),  # (text, has_vector)
})
_docs = st.lists(_doc, min_size=1, max_size=4)


def _build(docs, *, statuses, with_vectors):
    db = new_test_db()
    emb, store = FakeEmbedder(), InMemoryVectorStore()
    with db.engine.begin() as c:
        for i, d in enumerate(docs):
            _insert_document(c, f"doc-{i}", f"h-{i}")
            c.execute(text("UPDATE documents SET index_status=:s WHERE id=:i"),
                      {"s": statuses[i], "i": f"doc-{i}"})
            for j, (body, _) in enumerate(d["chunks"]):
                _chunk(c, f"doc-{i}", j, body)
    if with_vectors:
        for i, d in enumerate(docs):
            for j, (body, has_vec) in enumerate(d["chunks"]):
                if has_vec:
                    store.upsert([VectorPoint(point_id(f"doc-{i}", j), emb.embed([body])[0], {
                        "document_id": f"doc-{i}", "page_number": 1, "chunk_index": j, "chunk_text": body})])
    return db, store, emb, HybridRetriever(KeywordIndex(db.engine), store, emb, timeout_s=0.5)


def _ids(hits):
    return [(h.document_id, h.chunk_index, h.score) for h in hits]


# Feature: documind-ai, Property 53: Keyword search is independent of vectors and index status; semantic and hybrid search exclude failed-index documents
# **Validates: Requirements 10.1, 10.11, 10.12**
@settings(max_examples=100, deadline=None)
@given(docs=_docs, query=st.lists(st.sampled_from(_WORDS), min_size=1, max_size=2).map(" ".join))
def test_keyword_independent_and_failed_excluded(docs, query):
    statuses = [d["status"] for d in docs]
    # Baseline: every document indexed, no vectors at all.
    base_db, _, _, base = _build(docs, statuses=["indexed"] * len(docs), with_vectors=False)
    db, store, emb, r = _build(docs, statuses=statuses, with_vectors=True)
    try:
        expected = _ids(base.search(query, "keyword", 100))

        # Keyword: same results whatever the statuses, and with the store and embedder down.
        store.fail_with = VectorStoreError()
        emb.fail_with = RuntimeError("embedder down")
        emb.calls.clear()
        assert _ids(r.search(query, "keyword", 100)) == expected
        assert emb.calls == []
        store.fail_with = None
        emb.fail_with = None

        # Failed-index documents stay keyword-searchable.
        failed = {f"doc-{i}" for i, s in enumerate(statuses) if s == "failed"}
        q_words = set(query.split())
        for i, d in enumerate(docs):
            if f"doc-{i}" in failed and any(q_words & set(body.split()) for body, _ in d["chunks"]):
                assert any(h[0] == f"doc-{i}" for h in expected)

        # Semantic: never returns a failed-index document.
        assert not {h.document_id for h in r.search(query, "semantic", 100)} & failed

        # Hybrid: a failed document appears only through keyword, with a zero semantic component.
        kw_keys = {(h[0], h[1]) for h in expected}
        for h in r.search(query, "hybrid", 100):
            if h.document_id in failed:
                assert (h.document_id, h.chunk_index) in kw_keys
                assert h.score <= 0.5 + 1e-9
    finally:
        db.engine.dispose()
        base_db.engine.dispose()
