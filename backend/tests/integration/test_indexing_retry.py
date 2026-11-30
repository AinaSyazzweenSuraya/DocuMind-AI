"""Indexing Retry reuses the stored chunks (task 39.2; Req 9.11, 23.12) with fakes only."""
from __future__ import annotations

from app.models.document_chunk import DocumentChunk
from app.services import retry_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.retrieve import VectorStoreError
from tests.fixtures.fakes import FakeClassifier, FakeOcrEngine, InMemoryVectorStore, make_pdf_bytes
from tests.integration.test_indexing_stage import _chunks, _doc, _indexer, _run, _stale_point
from tests.integration.test_pipeline import _snap, _upload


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


def test_retry_reuses_stored_chunk_rows_and_reconciles_vectors(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down"))
    indexer, embedder, _ = _indexer(test_db, store=store)
    engine = FakeOcrEngine(default_text="hello world")
    _run(test_db, tmp_path, job_id, engine, indexer)
    assert _doc(test_db, doc_id).failed_stage == "indexing"
    before, ocr_calls = _rows(test_db, doc_id), len(engine.calls)
    assert before

    store.fail_with = None
    store.points["stale"] = _stale_point(doc_id)
    classifier = FakeClassifier(ClassificationResult("invoice", 0.9))
    retry_id = _retry(test_db, doc_id)
    _run(test_db, tmp_path, retry_id, engine, indexer, classifier)

    d, j, _ = _snap(test_db, doc_id, retry_id)
    assert len(engine.calls) == ocr_calls  # zero OCR calls
    assert _rows(test_db, doc_id) == before  # same ids, texts and chunk_index values
    assert "stale" not in store.points and len(store.points) == len(before)
    assert d.index_status == "indexed" and d.failed_stage != "indexing"
    assert j.stage_progress["indexing"]["status"] == "succeeded"
    assert len(classifier.calls) == 1  # the stage that never ran runs after indexing


def test_second_failure_keeps_chunks_and_allows_another_retry(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down"))
    indexer, _, _ = _indexer(test_db, store=store)
    engine = FakeOcrEngine(default_text="hello")
    _run(test_db, tmp_path, job_id, engine, indexer)
    before = _rows(test_db, doc_id)

    _run(test_db, tmp_path, _retry(test_db, doc_id), engine, indexer)
    d = _doc(test_db, doc_id)
    assert (d.status, d.failed_stage, d.index_status) == ("FAILED", "indexing", "failed")
    assert _rows(test_db, doc_id) == before

    store.fail_with = None
    _run(test_db, tmp_path, _retry(test_db, doc_id), engine, indexer)
    assert _doc(test_db, doc_id).index_status == "indexed" and len(store.points) == len(before)


def test_retry_without_stored_chunks_creates_them_from_ocr_text(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down"))
    indexer, _, _ = _indexer(test_db, store=store)
    engine = FakeOcrEngine(default_text="hello")
    _run(test_db, tmp_path, job_id, engine, indexer)
    with test_db.session_factory() as s:
        s.query(DocumentChunk).filter_by(document_id=doc_id).delete()
        s.commit()
    assert _chunks(test_db, doc_id) == []

    store.fail_with = None
    _run(test_db, tmp_path, _retry(test_db, doc_id), engine, indexer)
    assert _chunks(test_db, doc_id) and len(store.points) == len(_chunks(test_db, doc_id))
    assert _doc(test_db, doc_id).index_status == "indexed"
