"""Retry resumes at classification with fakes (task 23.4; Req 23.10, 23.11, 23.13)."""
from __future__ import annotations
import pytest
from app.models.document import Document
from app.repositories import ocr_results_repo
from app.services import retry_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.ollama_client import LlmUnavailable
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeOcrEngine, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload
def _go(db, tmp_path, job_id, classifier, engine):
    settings = _settings(tmp_path)
    settings.STAGE_MAX_RETRIES = 1
    deps = StageDeps(ocr_engine=lambda: engine, classifier=lambda: classifier)
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)
def _retry(db, doc_id):
    with db.session_factory() as s:
        job = retry_service.start_retry(s, doc_id)
        s.commit()
        return job.id, job.start_stage
def _failed_at_classification(db, tmp_path):
    doc_id, job_id = _upload(db, tmp_path, make_pdf_bytes(1), pages=1)
    _go(db, tmp_path, job_id, FakeClassifier(LlmUnavailable()), FakeOcrEngine(default_text="hello"))
    with db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert (d.status, d.failed_stage) == ("FAILED", "classification")
    return doc_id
def _ocr_snapshot(db, doc_id):
    with db.session_factory() as s:
        return [(r.page_number, r.extracted_text) for r in ocr_results_repo.list_by_document(s, doc_id)]
def test_resume_makes_no_ocr_calls_and_continues_to_extraction(test_db, tmp_path):
    doc_id = _failed_at_classification(test_db, tmp_path)
    before = _ocr_snapshot(test_db, doc_id)
    job_id, stage = _retry(test_db, doc_id)
    assert stage == "classification"
    engine, fake = FakeOcrEngine(default_text="other"), FakeClassifier(ClassificationResult("invoice", 0.95))
    _go(test_db, tmp_path, job_id, fake, engine)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert engine.calls == [] and len(fake.calls) == 1 and fake.calls[0][0] == "hello"
    assert _ocr_snapshot(test_db, doc_id) == before
    assert "preprocessing" not in j.stage_progress and "ocr" not in j.stage_progress
    assert j.stage_progress["classification"]["status"] == "succeeded" and "extraction" in j.stage_progress
    assert (d.document_type, d.classification_confidence) == ("invoice", 0.95)
    assert d.review_reason is None  # continued past classification (extraction belongs to task 24.x)
@pytest.mark.parametrize(
    "result,reason",
    [
        (ClassificationResult("invoice", 0.1), "low_confidence"),
        (ClassificationResult("unclassified", None), "unclassified"),
    ],
)
def test_uncertain_outcome_on_resume_ends_needs_review(test_db, tmp_path, result, reason):
    doc_id = _failed_at_classification(test_db, tmp_path)
    job_id, _ = _retry(test_db, doc_id)
    engine = FakeOcrEngine(default_text="other")
    _go(test_db, tmp_path, job_id, FakeClassifier(result), engine)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert engine.calls == []
    assert (d.status, d.review_reason, d.failed_stage, d.last_error) == ("NEEDS_REVIEW", reason, None, None)
    assert j.status == "succeeded" and "extraction" not in j.stage_progress
def test_second_failure_keeps_failed_stage_and_third_retry_is_accepted(test_db, tmp_path):
    doc_id = _failed_at_classification(test_db, tmp_path)
    job2, _ = _retry(test_db, doc_id)
    engine = FakeOcrEngine(default_text="other")
    _go(test_db, tmp_path, job2, FakeClassifier(LlmUnavailable()), engine)
    d, j, _ = _snap(test_db, doc_id, job2)
    assert (d.status, d.failed_stage) == ("FAILED", "classification") and d.last_error and j.status == "failed"
    assert engine.calls == []
    job3, stage = _retry(test_db, doc_id)
    assert stage == "classification" and job3 != job2
    with test_db.session_factory() as s:
        assert s.get(Document, doc_id).status == "PROCESSING"
