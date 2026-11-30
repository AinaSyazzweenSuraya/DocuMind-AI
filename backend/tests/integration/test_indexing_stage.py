"""Indexing stage in the pipeline (task 38.4; Req 9.6, 9.7, 9.11, 14.5, 14.15, 23.12) with fakes only."""
from __future__ import annotations

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.repositories import document_chunks_repo
from app.services import retry_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.embed import EmbeddingError
from app.services.ai.retrieve import VectorStoreError
from app.services.indexing_service import Indexer
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeEmbedder, FakeOcrEngine, InMemoryVectorStore, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload


def _run(db, tmp_path, job_id, engine, indexer, classifier=None):
    settings = _settings(tmp_path)
    settings.STAGE_MAX_RETRIES = 2
    settings.INDEX_TIMEOUT_S = 30
    classifier = classifier or FakeClassifier(ClassificationResult("unclassified", None))
    deps = StageDeps(ocr_engine=lambda: engine, classifier=lambda: classifier, indexer=lambda: indexer)
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown()


def _indexer(db, embedder=None, store=None):
    embedder, store = embedder or FakeEmbedder(), store or InMemoryVectorStore()
    return Indexer(db.session_factory, embedder, store, max_chars=500), embedder, store


def _chunks(db, doc_id):
    with db.session_factory() as s:
        return [(c.chunk_index, c.chunk_text) for c in document_chunks_repo.list_by_document(s, doc_id)]


def _doc(db, doc_id):
    from app.models.document import Document

    with db.session_factory() as s:
        d = s.get(Document, doc_id)
        s.expunge(d)
        return d


def _failed_audit(db, doc_id):
    with db.session_factory() as s:
        rows = s.scalars(select(AuditLog).where(AuditLog.document_id == doc_id, AuditLog.new_state == "FAILED")).all()
        return [r.failed_stage for r in rows]


def test_indexing_runs_before_classification_and_indexes(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    indexer, _, store = _indexer(test_db)
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text="hello world"), indexer)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.index_status, j.status) == ("NEEDS_REVIEW", "indexed", "succeeded"), d.last_error
    assert j.stage_progress["indexing"]["status"] == "succeeded"
    assert j.stage_progress["indexing"]["started_at"] <= j.stage_progress["classification"]["started_at"]
    assert _chunks(test_db, doc_id) and len(store.points) == len(_chunks(test_db, doc_id))


def test_embedding_failure_after_retries_fails_at_indexing_and_keeps_chunks(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    embedder = FakeEmbedder(fail_with=EmbeddingError("model offline"))
    indexer, _, store = _indexer(test_db, embedder)
    engine = FakeOcrEngine(default_text="hello world")
    classifier = FakeClassifier(ClassificationResult("invoice", 0.9))
    _run(test_db, tmp_path, job_id, engine, indexer, classifier)
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.index_status) == ("FAILED", "indexing", "failed")
    assert d.last_error and "model offline" in d.last_error
    assert j.status == "failed" and "model offline" in (j.error_details or "")
    assert j.stage_progress["indexing"]["status"] == "failed" and j.stage_progress["indexing"]["attempts"] == 3
    assert len(embedder.calls) == 3 and store.points == {}
    assert _chunks(test_db, doc_id)  # committed chunks retained
    assert len(rows) == 2 and all(r.status == "completed" for r in rows)  # OCR results retained
    assert classifier.calls == [] and "classification" not in j.stage_progress
    assert _failed_audit(test_db, doc_id) == ["indexing"]


def test_vector_store_failure_fails_at_indexing(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    indexer, _, _ = _indexer(test_db, store=InMemoryVectorStore(fail_with=VectorStoreError("qdrant down")))
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text="hello"), indexer)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.index_status) == ("FAILED", "indexing", "failed")
    assert "qdrant down" in d.last_error and "qdrant down" in j.error_details
    assert _chunks(test_db, doc_id)


def test_empty_text_is_not_failed_and_goes_to_review(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    indexer, embedder, store = _indexer(test_db)
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text=""), indexer)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.index_status) == ("NEEDS_REVIEW", "empty_text", "failed")
    assert d.failed_stage is None and d.last_error is None and j.status == "succeeded"
    assert _chunks(test_db, doc_id) == [] and embedder.calls == [] and store.points == {}


def test_retry_at_indexing_reconciles_vectors_without_repeating_ocr(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down"))
    indexer, _, _ = _indexer(test_db, store=store)
    engine = FakeOcrEngine(default_text="hello world")
    _run(test_db, tmp_path, job_id, engine, indexer)
    assert _doc(test_db, doc_id).failed_stage == "indexing"
    ocr_calls = len(engine.calls)
    assert ocr_calls == 2
    stored = _chunks(test_db, doc_id)

    store.fail_with = None
    store.points["stale"] = _stale_point(doc_id)
    with test_db.session_factory() as s:
        retry_job = retry_service.start_retry(s, doc_id)
        s.commit()
        retry_id = retry_job.id
    _run(test_db, tmp_path, retry_id, engine, indexer)
    d, j, rows = _snap(test_db, doc_id, retry_id)
    assert len(engine.calls) == ocr_calls  # OCR not repeated
    assert "preprocessing" not in j.stage_progress and "ocr" not in j.stage_progress
    assert (d.status, d.index_status, d.failed_stage) == ("NEEDS_REVIEW", "indexed", None)
    assert _chunks(test_db, doc_id) == stored
    assert "stale" not in store.points and len(store.points) == len(stored)


def _stale_point(doc_id):
    from app.services.ai.retrieve import VectorPoint

    return VectorPoint("stale", [1.0] + [0.0] * 7, {"document_id": doc_id, "chunk_index": 99})


def test_classification_sets_vector_document_type_best_effort(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    indexer, _, store = _indexer(test_db)
    calls = []

    class _Store:
        def delete_document(self, document_id):
            return None

        def set_document_type(self, document_id, document_type):
            calls.append((document_id, document_type))
            raise VectorStoreError("down")  # best effort: must not fail the run

    settings = _settings(tmp_path)
    settings.INDEX_TIMEOUT_S = 30
    classifier = FakeClassifier(ClassificationResult("invoice", 0.9))
    deps = StageDeps(ocr_engine=lambda: FakeOcrEngine(default_text="hello"), classifier=lambda: classifier,
                     indexer=lambda: indexer, vector_store=lambda: _Store())
    runner = JobRunner(test_db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown()
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert calls == [(doc_id, "invoice")]
    assert d.index_status == "indexed" and d.failed_stage != "classification"  # later stages are unconfigured
