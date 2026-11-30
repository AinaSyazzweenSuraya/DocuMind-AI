"""Validation stage in the pipeline with fakes (task 31.5; Req 7.1, 7.6, 14.9)."""
from __future__ import annotations

from app.models.document import Document
from app.repositories import validation_results_repo
from app.services import job_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import ExtractionOutcome
from app.services.ai.validate import ValidationRuleResult
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, FakeValidator, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload


def _go(db, tmp_path, job_id, extractor, validator, classifier=None):
    settings = _settings(tmp_path)
    classifier = classifier or FakeClassifier(ClassificationResult("invoice", 0.95))
    deps = StageDeps(
        ocr_engine=lambda: FakeOcrEngine(default_text="hello"), classifier=lambda: classifier,
        extractor=lambda: extractor, validator=lambda: validator,
    )
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)
    return classifier


def _rows(db, doc_id):
    with db.session_factory() as s:
        return [(r.validation_rule, r.result) for r in validation_results_repo.list_by_document(s, doc_id)]


def test_all_rules_pass_completes(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    v = FakeValidator()
    _go(test_db, tmp_path, job_id, FakeExtractor(), v)
    d, _, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason) == ("COMPLETED", None)
    assert _rows(test_db, doc_id) == [("required_fields", "pass")] and len(v.calls) == 1


def test_failed_rule_needs_review_validation_failed(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    v = FakeValidator([ValidationRuleResult("a", True), ValidationRuleResult("b", False, "bad")])
    _go(test_db, tmp_path, job_id, FakeExtractor(), v)
    d, _, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage) == ("NEEDS_REVIEW", "validation_failed", None)
    assert _rows(test_db, doc_id) == [("a", "pass"), ("b", "fail")]


def test_invalid_extraction_skips_validation(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    v = FakeValidator()
    ext = FakeExtractor(ExtractionOutcome('{"total": 1}', {"total": 1}, "invalid", "bad"))
    _go(test_db, tmp_path, job_id, ext, v)
    d, _, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason) == ("NEEDS_REVIEW", "extraction_invalid")
    assert v.calls == [] and _rows(test_db, doc_id) == []


def test_retry_at_validation_calls_no_earlier_stage_and_replaces_results(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    ext, v = FakeExtractor(), FakeValidator([ValidationRuleResult("b", False)])
    classifier = _go(test_db, tmp_path, job_id, ext, v)
    with test_db.session_factory() as s:
        job_id2 = job_service.create_and_enqueue(s, doc_id, "validation").id
        d = s.get(Document, doc_id)
        d.status = "PROCESSING"
        s.commit()
    v2 = FakeValidator([ValidationRuleResult("b", True)])
    _go(test_db, tmp_path, job_id2, ext, v2, classifier)
    d, _, _ = _snap(test_db, doc_id, job_id2)
    assert len(classifier.calls) == 1 and len(ext.calls) == 1 and len(v2.calls) == 1
    assert _rows(test_db, doc_id) == [("b", "pass")] and d.status == "COMPLETED"
