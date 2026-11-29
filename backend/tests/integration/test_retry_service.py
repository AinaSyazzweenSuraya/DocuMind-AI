"""Retry resumption with fakes (task 16.17)."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError, NotFoundError
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.repositories import documents_repo, jobs_repo
from app.services import retry_service
from app.services.stages.base import StageDeps
from app.services.status_service import Status, StatusTransitionService
from tests.fixtures.fakes import FakeOcrEngine, make_pdf_bytes
from tests.integration.test_pipeline import _run, _settings, _snap, _upload


def _failed_at_ocr(db, tmp_path):
    doc_id, job_id = _upload(db, tmp_path, make_pdf_bytes(2))
    _run(db, tmp_path, job_id, FakeOcrEngine({1: RuntimeError("down"), 2: RuntimeError("down")}))
    return doc_id


def _retry(db, doc_id):
    with db.session_factory() as s:
        job = retry_service.start_retry(s, doc_id)
        s.commit()
        return job.id, job.start_stage


def test_retry_at_ocr_makes_no_preprocessing_call_and_reuses_images(test_db, tmp_path):
    doc_id = _failed_at_ocr(test_db, tmp_path)
    images = sorted((tmp_path / "processed" / doc_id).rglob("*.png"))
    before = {p: p.stat().st_mtime_ns for p in images}
    job_id, stage = _retry(test_db, doc_id)
    assert stage == "ocr"
    with test_db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert (d.status, d.failed_stage, d.last_error) == ("PROCESSING", None, None)
        row = s.scalars(
            select(AuditLog).where(
                AuditLog.document_id == doc_id, AuditLog.previous_state == "FAILED", AuditLog.new_state == "PROCESSING"
            )
        ).one()
        assert "ocr" in str(row.details)
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text="again"))
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert d.status == "NEEDS_REVIEW" and j.status == "succeeded" and "preprocessing" not in j.stage_progress
    assert {p: p.stat().st_mtime_ns for p in images} == before
    assert [r.extracted_text for r in rows] == ["again", "again"]


def test_retry_at_preprocessing_runs_everything_and_second_failure_allows_another_retry(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, b"%PDF-1.4 broken", pages=1)
    _run(test_db, tmp_path, job_id, FakeOcrEngine())
    job2, stage = _retry(test_db, doc_id)
    assert stage == "preprocessing"
    _run(test_db, tmp_path, job2, FakeOcrEngine())
    d, j, _ = _snap(test_db, doc_id, job2)
    assert (d.status, d.failed_stage) == ("FAILED", "preprocessing") and j.status == "failed"
    job3, _ = _retry(test_db, doc_id)
    assert job3 not in (job_id, job2)


def test_retry_after_fix_runs_all_stages(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    _run(test_db, tmp_path, job_id, FakeOcrEngine({1: FakeOcrEngine.failed(1, "x")}))
    job2, stage = _retry(test_db, doc_id)
    eng = FakeOcrEngine(default_text="ok")
    _run(test_db, tmp_path, job2, eng)
    d, j, _ = _snap(test_db, doc_id, job2)
    assert stage == "ocr" and d.status == "NEEDS_REVIEW" and len(eng.calls) == 1


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "COMPLETED", "NEEDS_REVIEW", "APPROVED"])
def test_non_failed_status_gives_409_naming_status_without_change(test_db, tmp_path, status):
    with test_db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename="x.pdf", file_path="u/x.pdf", file_hash="hx", mime_type="application/pdf", file_size=1
        )
        svc = StatusTransitionService()
        path = {
            "PENDING": [], "PROCESSING": ["PROCESSING"], "COMPLETED": ["PROCESSING", "COMPLETED"],
            "NEEDS_REVIEW": ["PROCESSING", "NEEDS_REVIEW"], "APPROVED": ["PROCESSING", "NEEDS_REVIEW", "APPROVED"],
        }[status]
        for step in path:
            svc.transition(s, d.id, Status(step), actor="t", review_reason="unclassified")
        s.commit()
        doc_id = d.id
    with test_db.session_factory() as s:
        with pytest.raises(ConflictError) as e:
            retry_service.start_retry(s, doc_id)
        s.rollback()
        assert status in str(e.value) and e.value.status == 409
    with test_db.session_factory() as s:
        assert s.get(Document, doc_id).status == status
        assert jobs_repo.list_by_document(s, doc_id) == []


def test_unknown_id_is_404(test_db):
    with test_db.session_factory() as s:
        with pytest.raises(NotFoundError):
            retry_service.start_retry(s, "missing")
