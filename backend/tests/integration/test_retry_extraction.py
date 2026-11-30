"""Retry resumes at extraction with fakes (task 24.7; Req 23.10, 6.7, 6.8)."""
from __future__ import annotations

import pytest

from app.models.document import Document
from app.repositories import extraction_records_repo
from app.services import retry_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import ExtractionOutcome
from app.services.ai.ollama_client import LlmUnavailable
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload


def _go(db, tmp_path, job_id, extractor, classifier, engine):
    settings = _settings(tmp_path)
    settings.STAGE_MAX_RETRIES = 1
    deps = StageDeps(ocr_engine=lambda: engine, classifier=lambda: classifier, extractor=lambda: extractor)
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)


def _records(db, doc_id):
    with db.session_factory() as s:
        return [r.extraction_status for r in extraction_records_repo.list_by_document(s, doc_id)]


def _failed_at_extraction(db, tmp_path):
    doc_id, job_id = _upload(db, tmp_path, make_pdf_bytes(1), pages=1)
    _go(db, tmp_path, job_id, FakeExtractor(LlmUnavailable()),
        FakeClassifier(ClassificationResult("invoice", 0.95)), FakeOcrEngine(default_text="hello"))
    with db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert (d.status, d.failed_stage) == ("FAILED", "extraction")
    assert _records(db, doc_id) == ["failed"]
    return doc_id


def _retry(db, doc_id):
    with db.session_factory() as s:
        job = retry_service.start_retry(s, doc_id)
        s.commit()
        return job.id, job.start_stage


@pytest.mark.parametrize(
    "extractor,status,reason,failed_stage,statuses",
    [
        (FakeExtractor(), "COMPLETED", None, None, ["failed", "succeeded"]),
        (FakeExtractor(ExtractionOutcome('{"total": 1}', {"total": 1}, "invalid", "bad")),
         "NEEDS_REVIEW", "extraction_invalid", None, ["failed", "invalid"]),
        (FakeExtractor(LlmUnavailable()), "FAILED", None, "extraction", ["failed", "failed"]),
    ],
)
def test_resume_at_extraction(test_db, tmp_path, extractor, status, reason, failed_stage, statuses):
    doc_id = _failed_at_extraction(test_db, tmp_path)
    job_id, stage = _retry(test_db, doc_id)
    assert stage == "extraction"
    engine, classifier = FakeOcrEngine(default_text="other"), FakeClassifier(ClassificationResult("other", 0.1))
    _go(test_db, tmp_path, job_id, extractor, classifier, engine)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert engine.calls == [] and classifier.calls == []
    assert (d.status, d.review_reason, d.failed_stage) == (status, reason, failed_stage)
    assert (d.document_type, d.classification_confidence) == ("invoice", 0.95)
    assert _records(test_db, doc_id) == statuses
    assert "ocr" not in j.stage_progress and "classification" not in j.stage_progress
    if status == "FAILED":
        assert d.last_error  # a further Retry is accepted
        assert _retry(test_db, doc_id)[1] == "extraction"
