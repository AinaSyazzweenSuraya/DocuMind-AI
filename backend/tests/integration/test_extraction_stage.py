"""Extraction stage in the pipeline with fakes (task 24.6; Req 6.1, 6.7, 6.8, 14.7)."""
from __future__ import annotations

import json

import pytest

from app.repositories import extraction_records_repo, jobs_repo
from app.services import job_service
from app.services.ai.classify import ClassificationResult, OllamaClassifier
from app.services.ai.extract import ExtractionOutcome, OllamaExtractor
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, FakeOllamaClient, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload
from app.models.document import Document


def _go(db, tmp_path, job_id, extractor, classifier=None):
    settings = _settings(tmp_path)
    settings.STAGE_MAX_RETRIES = 3
    classifier = classifier or FakeClassifier(ClassificationResult("invoice", 0.95))
    deps = StageDeps(
        ocr_engine=lambda: FakeOcrEngine(default_text="hello"), classifier=lambda: classifier,
        extractor=lambda: extractor,
    )
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)


def _records(db, doc_id):
    with db.session_factory() as s:
        return [(r.extraction_status, r.document_type) for r in extraction_records_repo.list_by_document(s, doc_id)]


def test_valid_extraction_completes_and_saves_file(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    fake = FakeExtractor()
    _go(test_db, tmp_path, job_id, fake)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage) == ("COMPLETED", None, None)
    assert _records(test_db, doc_id) == [("succeeded", "invoice")]
    assert json.loads((tmp_path / "extracted" / f"{doc_id}.json").read_text("utf-8")) == {"total": "10.00"}
    assert j.stage_progress["extraction"]["status"] == "succeeded" and fake.calls[0][2] == 120


def test_invalid_extraction_needs_review_without_error_fields(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    fake = FakeExtractor(ExtractionOutcome('{"total": 1}', {"total": 1}, "invalid", "Strict validation failed"))
    _go(test_db, tmp_path, job_id, fake)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage, d.last_error) == (
        "NEEDS_REVIEW", "extraction_invalid", None, None
    )
    assert j.status == "succeeded" and "Strict validation failed" in (j.error_details or "")
    assert _records(test_db, doc_id) == [("invalid", "invoice")]


def test_non_json_output_needs_review(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    extractor = OllamaExtractor(FakeOllamaClient(default="not json"), PromptRegistry(num_ctx=8192))
    _go(test_db, tmp_path, job_id, extractor)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage, d.last_error) == (
        "NEEDS_REVIEW", "extraction_invalid", None, None
    )
    assert _records(test_db, doc_id) == [("failed", "invoice")]
    assert not (tmp_path / "extracted" / f"{doc_id}.json").exists()


def test_unreachable_llm_fails_at_extraction_and_stores_failed_record(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    fake = FakeExtractor(LlmUnavailable())
    _go(test_db, tmp_path, job_id, fake)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "extraction", None)
    assert d.last_error and j.status == "failed" and len(fake.calls) == 4
    assert _records(test_db, doc_id) == [("failed", "invoice")]


def test_timeout_on_every_attempt_fails_at_extraction(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    _go(test_db, tmp_path, job_id, FakeExtractor(TimeoutError("timed out")))
    d, _, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage) == ("FAILED", "extraction")
    assert _records(test_db, doc_id) == [("failed", "invoice")]


def test_extraction_only_start_skips_ocr_and_classification(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    classifier = FakeClassifier(ClassificationResult("invoice", 0.95))
    _go(test_db, tmp_path, job_id, FakeExtractor(), classifier)  # first run: OCR + classify + extract
    with test_db.session_factory() as s:
        d = s.get(Document, doc_id)
        d.status, d.review_reason, d.escalated = "NEEDS_REVIEW", "extraction_invalid", 1
        job = job_service.create_and_enqueue(s, doc_id, "extraction")
        job_id2 = job.id
        s.commit()
    ocr_calls = len(classifier.calls)
    fake = FakeExtractor()
    settings = _settings(tmp_path)
    deps = StageDeps(ocr_engine=lambda: FakeOcrEngine(default_text="hello"), classifier=lambda: classifier,
                     extractor=lambda: fake)
    runner = JobRunner(test_db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id2).result(30)
    finally:
        runner.shutdown(wait=True)
    d, j, _ = _snap(test_db, doc_id, job_id2)
    assert len(classifier.calls) == ocr_calls and len(fake.calls) == 1
    assert "classification" not in (j.stage_progress or {}) or j.stage_progress["classification"]["status"] != "succeeded"
    assert len(_records(test_db, doc_id)) == 2
