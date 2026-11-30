"""Property 20: re-indexing replaces chunks atomically, no stale chunks or vectors after success (task 38.6)."""
import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import text

from app.repositories import document_chunks_repo, documents_repo, ocr_results_repo
from app.services import chunking
from app.services.ai.retrieve import VectorStoreError
from app.services.indexing_service import Indexer, IndexingError
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore
from tests.integration.test_indexing_service import _seed

pytestmark = pytest.mark.property

MAX_CHARS = 60
WORDS = ["alpha", "beta", "gamma", "delta", "invoice", "total", "receipt", "coffee"]

_sentence = st.lists(st.sampled_from(WORDS), min_size=1, max_size=12).map(lambda w: " ".join(w) + ".")
_page_text = st.lists(_sentence, min_size=1, max_size=4).map(" ".join)
_pages = st.lists(_page_text, min_size=1, max_size=4)


def _set_pages(db, pages):  # noqa: ANN001
    with db.session_factory() as s:
        for i, body in enumerate(pages):
            ocr_results_repo.upsert_page(
                s, document_id="doc-1", page_number=i + 1, ocr_engine="fake", status="completed", extracted_text=body
            )
        s.commit()


# Feature: documind-ai, Property 20: Re-indexing replaces chunks atomically and never leaves stale chunks or vectors after success
# **Validates: Requirements 9.8, 9.9, 9.11**
@settings(max_examples=100, deadline=None)
@given(old=_pages, new=_pages, failed_attempt=st.booleans())
def test_reindex_replaces_chunks_and_vectors_with_no_stale_data(old, new, failed_attempt):
    db = new_test_db()
    _seed(db, pages=tuple((i + 1, t) for i, t in enumerate(old)))
    store = InMemoryVectorStore()
    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=MAX_CHARS).index_document("doc-1")

    # Change the OCR text: drop any page beyond the new page count, update the rest.
    with db.session_factory() as s:
        for r in ocr_results_repo.list_by_document(s, "doc-1"):
            if r.page_number > len(new):
                s.delete(r)
        s.commit()
    _set_pages(db, new)

    if failed_attempt:  # a failed run in between must not prevent a later successful re-index
        store.fail_with = VectorStoreError("down")
        with pytest.raises(IndexingError):
            Indexer(db.session_factory, FakeEmbedder(), store, max_chars=MAX_CHARS).index_document("doc-1")
        store.fail_with = None

    Indexer(db.session_factory, FakeEmbedder(), store, max_chars=MAX_CHARS).index_document("doc-1")

    expected = [(c["page_number"], c["chunk_index"], c["chunk_text"]) for c in chunking.chunk_pages(
        [(i + 1, t) for i, t in enumerate(new)], MAX_CHARS)]
    with db.session_factory() as s:
        rows = document_chunks_repo.list_by_document(s, "doc-1")
        chunks = [(c.page_number, c.chunk_index, c.chunk_text) for c in rows]
        status = documents_repo.get(s, "doc-1").index_status
    with db.engine.connect() as c:
        fts = c.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()
    assert chunks == expected
    assert fts == len(expected)
    assert status == "indexed"
    vec = sorted((p.payload["page_number"], p.payload["chunk_index"], p.payload["chunk_text"])
                 for p in store.points.values())
    assert vec == sorted(expected)
