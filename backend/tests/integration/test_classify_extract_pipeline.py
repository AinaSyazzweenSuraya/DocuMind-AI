"""Phase 3 pipeline scenarios not covered by the stage tests (task 26.1; Req 5.4, 5.5, 6.7, 6.8, 20.1).

Happy path, low confidence, unclassified, empty text, schema failure and LLM timeout are covered in
test_classification_stage.py and test_extraction_stage.py. This module adds the chain-level checks:
the happy path audit trail, and a re-extraction on a NEEDS_REVIEW document that keeps the older row.
"""
from __future__ import annotations

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.repositories import extraction_records_repo
from app.services import job_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import ExtractionOutcome
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from app.services.status_service import TRANSITIONS, Status, StatusTransitionService
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _snap, _upload


def _run(db, tmp_path, job_id, extractor):
    settings = _settings(tmp_path)
    deps = StageDeps(
        ocr_engine=lambda: FakeOcrEngine(default_text="hello"),
        classifier=lambda: FakeClassifier(ClassificationResult("invoice", 0.95)),
        extractor=lambda: extractor,
    )
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)


def _assert_audit_is_legal(db, doc_id):
    with db.session_factory() as s:
        rows = s.scalars(select(AuditLog).where(AuditLog.document_id == doc_id).order_by(AuditLog.created_at)).all()
    seen = [(r.previous_state, r.new_state) for r in rows if (r.details or {}).get("event") != "document_type_override"]
    assert seen
    for old, new in seen:
        assert Status(new) in TRANSITIONS[Status(old)], (old, new)
    return seen


def test_happy_path_audit_trail_is_legal(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    _run(test_db, tmp_path, job_id, FakeExtractor())
    d, _, _ = _snap(test_db, doc_id, job_id)
    assert d.status == "COMPLETED"
    seen = _assert_audit_is_legal(test_db, doc_id)
    assert seen[-1][1] == "COMPLETED"


def test_reextraction_on_needs_review_keeps_older_row(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    _run(test_db, tmp_path, job_id, FakeExtractor(ExtractionOutcome('{"total": 1}', {"total": 1}, "invalid", "bad")))
    d, _, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason) == ("NEEDS_REVIEW", "extraction_invalid")
    with test_db.session_factory() as s:
        (older,) = extraction_records_repo.list_by_document(s, doc_id)
        older_snapshot = (older.id, older.raw_output, older.extraction_status)

    with test_db.session_factory() as s:
        StatusTransitionService().transition(s, doc_id, Status.PROCESSING, actor="api", reason="extract")
        job2 = job_service.create_and_enqueue(s, doc_id, "extraction").id
        s.commit()
    _run(test_db, tmp_path, job2, FakeExtractor())

    d, j, _ = _snap(test_db, doc_id, job2)
    assert (d.status, d.review_reason, d.failed_stage) == ("COMPLETED", None, None)
    assert j.status == "succeeded"
    with test_db.session_factory() as s:
        rows = extraction_records_repo.list_by_document(s, doc_id)
    assert len(rows) == 2
    kept = next(r for r in rows if r.id == older_snapshot[0])
    assert (kept.id, kept.raw_output, kept.extraction_status) == older_snapshot
    assert sorted(r.extraction_status for r in rows) == ["invalid", "succeeded"]
    _assert_audit_is_legal(test_db, doc_id)
