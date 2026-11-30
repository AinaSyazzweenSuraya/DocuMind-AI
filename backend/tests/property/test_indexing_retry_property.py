"""Property 52: the indexing Retry reuses the stored chunks and repeats no earlier stage (task 39.3)."""
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.models.document_chunk import DocumentChunk
from app.services import retry_service
from app.services.ai.embed import EmbeddingError
from app.services.ai.retrieve import VectorStoreError
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, FakeOcrEngine, InMemoryVectorStore, make_pdf_bytes
from tests.integration.test_indexing_stage import _doc, _indexer, _run, _stale_point
from tests.integration.test_pipeline import _snap, _upload

pytestmark = pytest.mark.property


def _rows(db, doc_id):
    with db.session_factory() as s:
        return [
            (c.id, c.chunk_index, c.chunk_text)
            for c in s.query(DocumentChunk).filter_by(document_id=doc_id).order_by(DocumentChunk.chunk_index)
        ]


def _retry(db, doc_id):
    with db.session_factory() as s:
        job = retry_service.start_retry(s, doc_id)
        s.commit()
        return job.id


# Feature: documind-ai, Property 52: Indexing Retry reuses the stored chunks and repeats no earlier stage
# **Validates: Requirements 9.11, 23.10, 23.12, 23.13**
@settings(max_examples=100, deadline=None)
@given(
    pages=st.integers(1, 3),
    words=st.lists(st.text(alphabet="abcdefghij", min_size=1, max_size=12), min_size=1, max_size=150),
    kind=st.sampled_from(["vector_store", "embedder"]),
    stored=st.booleans(),
    stale=st.booleans(),
    second_failure=st.booleans(),
)
def test_indexing_retry_reuses_chunks_and_repeats_no_earlier_stage(
    pages, words, kind, stored, stale, second_failure
):
    db = new_test_db()
    text = " ".join(words)
    if kind == "vector_store":
        error = VectorStoreError("qdrant down")
        store, embedder = InMemoryVectorStore(fail_with=error), FakeEmbedder()
    else:
        error = EmbeddingError("model offline")
        store, embedder = InMemoryVectorStore(), FakeEmbedder(fail_with=error)

    def heal():
        store.fail_with = None
        embedder.fail_with = None

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        doc_id, job_id = _upload(db, tmp_path, make_pdf_bytes(pages), pages=pages)
        indexer, _, _ = _indexer(db, embedder=embedder, store=store)
        engine = FakeOcrEngine(default_text=text)
        _run(db, tmp_path, job_id, engine, indexer)
        assert _doc(db, doc_id).failed_stage == "indexing"

        if not stored:
            with db.session_factory() as s:
                s.query(DocumentChunk).filter_by(document_id=doc_id).delete()
                s.commit()
            assert _rows(db, doc_id) == []
        before = _rows(db, doc_id)
        ocr_calls = len(engine.calls)

        if second_failure:
            _run(db, tmp_path, _retry(db, doc_id), engine, indexer)
            d = _doc(db, doc_id)
            assert (d.status, d.failed_stage, d.index_status) == ("FAILED", "indexing", "failed")
            assert len(engine.calls) == ocr_calls
            if stored:
                assert _rows(db, doc_id) == before
            before = _rows(db, doc_id)

        heal()
        if stale:
            store.points["stale"] = _stale_point(doc_id)
        retry_id = _retry(db, doc_id)
        _run(db, tmp_path, retry_id, engine, indexer)

        d, j, _ = _snap(db, doc_id, retry_id)
        after = _rows(db, doc_id)
        assert len(engine.calls) == ocr_calls  # zero OCR calls
        if stored or second_failure:
            assert after == before  # same ids, texts and chunk_index values
        assert after  # chunks exist (created from stored OCR text when none were stored)
        assert [r[1] for r in after] == list(range(len(after)))
        assert "stale" not in store.points
        assert {p.payload["document_id"] for p in store.points.values()} == {doc_id}
        assert len(store.points) == len(after)
        assert d.index_status == "indexed" and d.failed_stage != "indexing"
        assert d.status != "FAILED"  # final status decided after the remaining stages
        assert j.stage_progress["indexing"]["status"] == "succeeded"
