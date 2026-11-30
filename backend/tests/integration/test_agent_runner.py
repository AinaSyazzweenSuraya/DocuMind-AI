"""agent_runner with fakes (task 50.2; Req 14.2 to 14.5, 14.15)."""
from __future__ import annotations

import time

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.services.agent_runner import ESCALATION_BUDGET_S, make_agent_executor
from app.services.ai.agent import SimpleAgent
from app.services.ai.classify import ClassificationResult
from app.services.ai.ollama_client import LlmUnavailable
from app.services.job_runner import JobRunner
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, FakeValidator, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload


def _go(db, tmp_path, job_id, classifier, retries=0, agent=None, validator=None):
    settings = _settings(tmp_path)
    settings.STAGE_MAX_RETRIES = retries
    deps = StageDeps(
        ocr_engine=lambda: FakeOcrEngine(default_text="hello"), classifier=lambda: classifier,
        extractor=lambda: FakeExtractor(), validator=(lambda: validator) if validator else None,
    )
    executor = make_agent_executor(settings, deps, agent or SimpleAgent(0.7), sleep=lambda s: None)
    runner = JobRunner(db.session_factory, settings, executor=executor)
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)


def _audits(db, doc_id):
    with db.session_factory() as s:
        rows = s.scalars(select(AuditLog).where(AuditLog.document_id == doc_id, AuditLog.new_state != "PENDING")).all()
        return [(r.previous_state, r.new_state, r.review_reason, r.failed_stage) for r in rows]


def test_failure_after_retries_sets_failed_with_failed_stage(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    fake = FakeClassifier(LlmUnavailable())
    _go(test_db, tmp_path, job_id, fake, retries=3)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert len(fake.calls) == 4  # 1 attempt + 3 retries, the executor's single retry mechanism
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "classification", None) and d.last_error
    assert j.status == "failed" and j.stage_progress["classification"]["attempts"] == 4
    assert _audits(test_db, doc_id) == [
        ("PENDING", "PROCESSING", None, None), ("PROCESSING", "FAILED", None, "classification"),
    ]


def test_escalation_audits_review_reason_within_budget(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    t0 = time.monotonic()
    _go(test_db, tmp_path, job_id, FakeClassifier(ClassificationResult("invoice", 0.1)))
    elapsed = time.monotonic() - t0
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage, d.last_error) == ("NEEDS_REVIEW", "low_confidence", None, None)
    assert j.status == "succeeded" and "extraction" not in j.stage_progress
    assert _audits(test_db, doc_id)[-1] == ("PROCESSING", "NEEDS_REVIEW", "low_confidence", None)
    assert elapsed < 30 * ESCALATION_BUDGET_S  # generous: the whole run, not only the decision


def test_validation_failure_escalates_and_clean_run_completes(test_db, tmp_path):
    from app.services.ai.validate import ValidationRuleResult

    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    bad = FakeValidator([ValidationRuleResult("required_fields", False, "missing")])
    _go(test_db, tmp_path, job_id, FakeClassifier(ClassificationResult("invoice", 0.95)), validator=bad)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason) == ("NEEDS_REVIEW", "validation_failed")
    assert list(j.stage_progress) and j.stage_progress["validation"]["status"] == "succeeded"
    assert len([a for a in _audits(test_db, doc_id) if a[1] == "NEEDS_REVIEW"]) == 1
