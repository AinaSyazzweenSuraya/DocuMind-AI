"""Property 19: indexing writes chunks first and leaves the document safely queryable on failure (task 38.5)."""
import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import text

from app.repositories import document_chunks_repo, documents_repo
from app.services import chunking
from app.services.ai.embed import EmbeddingError
from app.services.ai.retrieve import VectorStoreError, keyword_search, point_id
from app.services.indexing_service import NO_TEXT_NOTE, Indexer, IndexingError
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore
from tests.integration.test_indexing_service import _seed

pytestmark = pytest.mark.property

MAX_CHARS = 60
WORDS = ["alpha", "beta", "gamma", "delta", "invoice", "total", "receipt", "coffee"]
PAYLOAD_KEYS = {"document_id", "page_number", "chunk_index", "document_type", "chunk_text"}

_sentence = st.lists(st.sampled_from(WORDS), min_size=1, max_size=12).map(lambda w: " ".join(w) + ".")
_page_text = st.one_of(st.just(""), st.lists(_sentence, min_size=1, max_size=4).map(" ".join))
_pages = st.lists(_page_text, min_size=0, max_size=4)
_failure = st.sampled_from(["none", "embedding", "store_upsert", "store_delete"])
_doc_type = st.sampled_from([None, "invoice", "receipt"])


class UpsertFailsStore(InMemoryVectorStore):
    def upsert(self, points):  # noqa: ANN001
        raise VectorStoreError("write rejected")


def _snapshot(db, store):  # noqa: ANN001
    with db.session_factory() as s:
        chunks = [(c.page_number, c.chunk_index, c.chunk_text) for c in document_chunks_repo.list_by_document(s, "doc-1")]
        status = documents_repo.get(s, "doc-1").index_status
    with db.engine.connect() as c:
        fts = c.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()
    return chunks, fts, status, dict(store.points)


# Feature: documind-ai, Property 19: Indexing writes chunks first and leaves the document safely queryable on failure
# **Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.10**
@settings(max_examples=100, deadline=None)
@given(pages=_pages, failure=_failure, doc_type=_doc_type)
def test_indexing_writes_chunks_first_and_stays_queryable_on_failure(pages, failure, doc_type):
    db = new_test_db()
    numbered = [(i + 1, t) for i, t in enumerate(pages)]
    _seed(db, pages=tuple(numbered))
    if doc_type is not None:
        with db.session_factory() as s:
            documents_repo.get(s, "doc-1").document_type = doc_type
            s.commit()
    expected = chunking.chunk_pages(numbered, MAX_CHARS)

    seen: dict = {}
    store = UpsertFailsStore() if failure == "store_upsert" else InMemoryVectorStore()
    if failure == "store_delete":
        store.fail_with = VectorStoreError("store down")

    class SpyEmbedder(FakeEmbedder):
        def embed(self, texts):  # noqa: ANN001
            # Chunks and FTS rows are already committed (visible to another connection); no vector yet.
            seen["snapshot"] = _snapshot(db, store)
            return super().embed(texts)

    embedder = SpyEmbedder(fail_with=EmbeddingError("encode failed") if failure == "embedding" else None)
    indexer = Indexer(db.session_factory, embedder, store, max_chars=MAX_CHARS)

    if not expected:  # empty text: zero chunks, failed status, "no text available", not an error
        out = indexer.index_document_outcome("doc-1")
        assert out.chunks == 0 and out.note == NO_TEXT_NOTE
        assert embedder.calls == []
        assert _snapshot(db, store) == ([], 0, "failed", {})
        return

    want_chunks = [(c["page_number"], c["chunk_index"], c["chunk_text"]) for c in expected]
    if failure == "none":
        assert indexer.index_document("doc-1") == len(expected)
    else:
        with pytest.raises(IndexingError) as ei:
            indexer.index_document("doc-1")
        assert ei.value.phase == ("embedding" if failure == "embedding" else "vector_store")

    # chunks and FTS rows were committed before any embedding or vector write
    pre_chunks, pre_fts, _, pre_points = seen["snapshot"]
    assert pre_chunks == want_chunks and pre_fts == len(expected) and pre_points == {}

    chunks, fts, status, points = _snapshot(db, store)
    assert chunks == want_chunks and fts == len(expected)  # retained in every case
    if failure == "none":
        assert status == "indexed"
        assert set(points) == {point_id("doc-1", c["chunk_index"]) for c in expected}
        for c in expected:
            p = points[point_id("doc-1", c["chunk_index"])]
            assert set(p.payload) == PAYLOAD_KEYS
            assert p.payload["document_id"] == "doc-1"
            assert p.payload["page_number"] == c["page_number"]
            assert p.payload["chunk_index"] == c["chunk_index"]
            assert p.payload["document_type"] == (doc_type or "unclassified")
            assert p.payload["chunk_text"] == c["chunk_text"]
    else:
        assert status == "failed"
        assert points == {}  # no vector written on embedding failure or a rejecting/unavailable store

    # the document stays retrievable relationally and by keyword search
    with db.session_factory() as s:
        assert documents_repo.get(s, "doc-1") is not None
    word = expected[0]["chunk_text"].split()[0].strip(".")
    with db.engine.connect() as c:
        assert any(h for h in keyword_search(c, word))
