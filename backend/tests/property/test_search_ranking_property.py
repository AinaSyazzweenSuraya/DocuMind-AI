"""Property 21 (task 40.5): search ranks, caps, normalizes, and shapes results correctly per mode."""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.ai.retrieve import (
    HybridRetriever,
    KeywordIndex,
    VectorPoint,
    hybrid_scores,
    keyword_scores,
    keyword_search,
    point_id,
    rank_scores,
    semantic_score,
)
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore, _cosine
from tests.integration.test_chunks_fts import _chunk
from tests.integration.test_schema_wide import _insert_document

pytestmark = pytest.mark.property

_keys = st.tuples(st.sampled_from(["d1", "d2", "d3"]), st.integers(0, 80))
_bm25 = st.dictionaries(_keys, st.floats(-50.0, -1e-6, allow_nan=False), max_size=60)
_cos = st.dictionaries(_keys, st.floats(-1.0, 1.0, allow_nan=False), max_size=60)


# Feature: documind-ai, Property 21: Search ranks, caps, normalizes, and shapes results correctly per mode
# **Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.7**
@settings(max_examples=100, deadline=None)
@given(bm25=_bm25, cos=_cos)
def test_scoring_functions_rank_cap_and_normalize(bm25, cos):
    kw = keyword_scores(bm25)
    assert set(kw) == set(bm25)
    assert all(0.0 <= v <= 1.0 for v in kw.values())
    if bm25 and len(set(bm25.values())) == 1:
        assert set(kw.values()) == {1.0}
    elif bm25:
        assert max(kw.values()) == 1.0 and min(kw.values()) == 0.0
    # monotone: lower bm25 (better) never gets a lower normalized score
    for a in bm25:
        for b in bm25:
            if bm25[a] < bm25[b]:
                assert kw[a] >= kw[b]

    sem = {k: semantic_score(v) for k, v in cos.items()}
    assert all(0.0 <= v <= 1.0 for v in sem.values())
    assert all(sem[k] == pytest.approx((cos[k] + 1) / 2) for k in cos)

    hyb = hybrid_scores(kw, sem)
    assert set(hyb) == set(kw) | set(sem)
    for k, v in hyb.items():
        assert v == pytest.approx(0.5 * kw.get(k, 0.0) + 0.5 * sem.get(k, 0.0))

    for scores in (kw, sem, hyb):
        ranked = rank_scores(scores)
        assert len(ranked) == min(10, len(scores))
        assert [s for _, s in ranked] == sorted((s for _, s in ranked), reverse=True)
        assert all(scores[k] == s for k, s in ranked)
        if len(scores) > len(ranked):
            assert min(s for _, s in ranked) >= max(s for k, s in scores.items() if k not in dict(ranked))
    assert rank_scores({}) == []


_words = ["alpha", "beta", "gamma", "delta", "omega"]
_chunk_text = st.lists(st.sampled_from(_words), min_size=1, max_size=12).map(" ".join)
_vec = st.lists(st.integers(-10, 10).map(lambda i: i / 10), min_size=8, max_size=8)
_chunk_spec = st.tuples(st.sampled_from(["doc-1", "doc-2", "doc-3"]), _chunk_text, _vec)


def _build(chunks):
    db = new_test_db()
    emb = FakeEmbedder()
    store = InMemoryVectorStore()
    with db.engine.begin() as c:
        for n in (1, 2, 3):
            _insert_document(c, f"doc-{n}", f"h-{n}")
        counters: dict[str, int] = {}
        for doc, body, _ in chunks:
            idx = counters.get(doc, 0)
            counters[doc] = idx + 1
            _chunk(c, doc, idx, body)
    counters = {}
    vectors: dict[tuple[str, int], list[float]] = {}
    for doc, body, vec in chunks:
        idx = counters.get(doc, 0)
        counters[doc] = idx + 1
        vectors[(doc, idx)] = vec
        store.upsert([VectorPoint(point_id(doc, idx), vec,
                                  {"document_id": doc, "page_number": 1, "chunk_index": idx, "chunk_text": body})])
    return db, emb, store, vectors


def _check_shape(hits, texts):
    for h in hits:
        assert isinstance(h.document_id, str) and h.page_number >= 1 and h.chunk_index >= 0
        assert h.chunk_text == texts[(h.document_id, h.chunk_index)]
        assert 0.0 <= h.score <= 1.0
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


# Feature: documind-ai, Property 21: Search ranks, caps, normalizes, and shapes results correctly per mode
# **Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.7**
@settings(max_examples=100, deadline=None)
@given(chunks=st.lists(_chunk_spec, max_size=40), query=st.lists(st.sampled_from(_words), min_size=1, max_size=3).map(" ".join))
def test_retriever_modes_rank_cap_and_shape(chunks, query):
    db, emb, store, vectors = _build(chunks)
    try:
        retriever = HybridRetriever(KeywordIndex(db.engine), store, emb, timeout_s=2)
        texts = {}
        counters: dict[str, int] = {}
        for doc, body, _ in chunks:
            idx = counters.get(doc, 0)
            counters[doc] = idx + 1
            texts[(doc, idx)] = body
        with db.engine.connect() as conn:
            raw = {(h.document_id, h.chunk_index): h.bm25 for h in keyword_search(conn, query, 50)}
        qvec = emb.embed([query])[0]
        sem = {k: (_cosine(qvec, v) + 1) / 2 for k, v in vectors.items()}
        lo, hi = (min(-b for b in raw.values()), max(-b for b in raw.values())) if raw else (0, 0)
        kn = {k: 1.0 if hi == lo else (-b - lo) / (hi - lo) for k, b in raw.items()}
        expected = {
            "keyword": kn,
            "semantic": sem,
            "hybrid": {k: 0.5 * kn.get(k, 0.0) + 0.5 * sem.get(k, 0.0) for k in kn.keys() | sem.keys()},
        }
        for mode, exp in expected.items():
            hits = retriever.search(query, mode, 10)
            assert len(hits) == min(10, len(exp))
            _check_shape(hits, texts)
            assert {(h.document_id, h.chunk_index) for h in hits} <= set(exp)
            for h in hits:
                assert h.score == pytest.approx(exp[(h.document_id, h.chunk_index)], abs=1e-9)
            top = sorted(exp.values(), reverse=True)[:10]
            assert [h.score for h in hits] == pytest.approx(top, abs=1e-9)
            if mode == "keyword":  # ordered by descending -bm25
                assert [raw[(h.document_id, h.chunk_index)] for h in hits] == sorted(
                    raw[(h.document_id, h.chunk_index)] for h in hits
                )
        if not chunks:
            assert all(retriever.search(query, m, 10) == [] for m in expected)
    finally:
        db.engine.dispose()


def test_more_than_fifty_candidates_are_capped_at_ten():
    chunks = [("doc-1", "alpha beta", [(i % 7 - 3) / 3, 1.0, 0.5, 0.0, 0.0, 0.2, 0.1, 0.3]) for i in range(60)]
    db, emb, store, _ = _build(chunks)
    try:
        retriever = HybridRetriever(KeywordIndex(db.engine), store, emb, timeout_s=2)
        for mode in ("keyword", "semantic", "hybrid"):
            hits = retriever.search("alpha", mode, 10)
            assert len(hits) == 10 and [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    finally:
        db.engine.dispose()
