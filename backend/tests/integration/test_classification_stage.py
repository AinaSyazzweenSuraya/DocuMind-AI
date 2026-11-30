"""Classification stage in the pipeline with fakes (task 23.3; Req 5.4-5.10)."""
from __future__ import annotations

import pytest

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.services.ai.classify import ClassificationResult, OllamaClassifier
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, FakeOllamaClient, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload
from sqlalchemy import select


def _go(db, tmp_path, job_id, classifier, text="hello"):
    settings = _settings(tmp_path)
    settings.STAGE_MAX_RETRIES = 3
    deps = StageDeps(
        ocr_engine=lambda: FakeOcrEngine(default_text=text), classifier=lambda: classifier,
        extractor=lambda: FakeExtractor(),
    )
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)


def _audit(db, doc_id):
    with db.session_factory() as s:
        rows = s.scalars(select(AuditLog).where(AuditLog.document_id == doc_id, AuditLog.new_state != "PENDING")).all()
        return [(r.new_state, f"{r.review_reason} {r.failed_stage}") for r in rows]


def test_high_confidence_continues_and_is_persisted(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    fake = FakeClassifier(ClassificationResult("invoice", 0.95))
    _go(test_db, tmp_path, job_id, fake)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.document_type, d.classification_confidence) == ("invoice", 0.95)
    assert j.stage_progress["classification"]["status"] == "succeeded"
    assert j.stage_progress["extraction"]["status"] == "succeeded"  # continued past classification
    assert fake.calls and fake.calls[0][0] == "hello"


@pytest.mark.parametrize(
    "result,text,reason",
    [
        (ClassificationResult("invoice", 0.1), "hello", "low_confidence"),
        (ClassificationResult("unclassified", None), "hello", "unclassified"),
        (ClassificationResult("unclassified", None), "", "empty_text"),
    ],
)
def test_uncertainty_ends_needs_review_without_error_fields(test_db, tmp_path, result, text, reason):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    _go(test_db, tmp_path, job_id, FakeClassifier(result), text=text)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage, d.last_error) == ("NEEDS_REVIEW", reason, None, None)
    assert j.status == "succeeded" and j.stage_progress["classification"]["status"] == "succeeded"
    assert "extraction" not in j.stage_progress
    assert any(reason in details for state, details in _audit(test_db, doc_id) if state == "NEEDS_REVIEW")


def test_unreachable_ollama_fails_at_classification_after_retries(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    fake = FakeClassifier(LlmUnavailable())
    _go(test_db, tmp_path, job_id, fake)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "classification", None)
    assert d.last_error and j.status == "failed" and len(fake.calls) == 4
    assert any("classification" in details for state, details in _audit(test_db, doc_id) if state == "FAILED")


def test_unparsable_response_fails_at_classification(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    classifier = OllamaClassifier(FakeOllamaClient(default="not json"), PromptRegistry(num_ctx=8192))
    _go(test_db, tmp_path, job_id, classifier)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "classification", None)
    assert j.status == "failed"
