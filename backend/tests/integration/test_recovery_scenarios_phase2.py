"""Phase 2 recovery scenarios (task 16.19; design 23; Req 23.14, 23.3, 23.5, 23.7, 23.8, 23.9, 4.6, 21.4).

One test per scenario row that exists in Phase 2. Every case asserts the resulting status and fields and that
each observed ``audit_log`` transition is an edge of ``TRANSITIONS``. Cases that already have a detailed test
elsewhere are driven here again only through their recovery path; the detailed tests are named below.

Detailed coverage elsewhere:
- 1a/1b sweep combinations: tests/integration/test_startup_sweep.py
- 4a/4b pipeline outcomes: tests/integration/test_pipeline.py, test_ocr_stage.py
- 7a watchdog: tests/integration/test_job_watchdog.py; 7b executor: tests/integration/test_stage_executor.py
- 6 queue full: tests/api/test_documents_upload.py::test_queue_full
- 8 delete while PROCESSING: tests/api/test_document_delete.py; 9 Retry 409: tests/api/test_retry_endpoint.py
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.ocr_result import OcrResult
from app.models.processing_job import ProcessingJob
from app.repositories import jobs_repo
from app.services import retry_service
from app.services.job_watchdog import JobWatchdog
from app.services.stage_executor import StageExecutor, StageTimeout
from app.services.status_service import TRANSITIONS, Status
from tests.api.test_ocr_and_job_endpoints import _pdf, _set_status, _uploaded, ctx  # noqa: F401
from tests.fixtures.fakes import FakeOcrEngine, make_pdf_bytes
from tests.integration.test_job_watchdog import _env as _watchdog_env
from tests.integration.test_pipeline import _run, _snap, _upload
from tests.integration.test_startup_sweep import _doc, _make, _sweep


def _assert_transitions_valid(session_factory, document_id=None):
    """Every audit_log row that records a status change is an edge of TRANSITIONS."""
    with session_factory() as s:
        q = select(AuditLog)
        if document_id:
            q = q.where(AuditLog.document_id == document_id)
        rows = s.scalars(q).all()
        seen = []
        for r in rows:
            if (r.details or {}).get("event") == "document_type_override":
                continue
            seen.append((r.previous_state, r.new_state))
            assert Status(r.new_state) in TRANSITIONS[Status(r.previous_state)], (r.previous_state, r.new_state)
        return seen


def _retry_start(db, doc_id):
    with db.session_factory() as s:
        job = retry_service.start_retry(s, doc_id)
        s.commit()
        return job.start_stage


# ---- 1a / 1b: startup sweep ------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "document_status,job_status,stage,start,expected_stage",
    [
        ("PROCESSING", "running", "ocr", "preprocessing", "ocr"),
        ("PROCESSING", "queued", None, "ocr", "ocr"),
        ("PROCESSING", None, None, "preprocessing", "preprocessing"),
    ],
    ids=["running-job", "queued-job-on-processing-doc", "jobless-processing-doc"],
)
def test_1a_startup_sweep_fails_interrupted_document_and_retry_resumes_there(
    test_db, document_status, job_status, stage, start, expected_stage
):
    doc_id, _ = _make(test_db, 1, document_status, job_status, current_stage=stage, start=start)
    _sweep(test_db)
    status, failed_stage, last_error = _doc(test_db, doc_id)
    assert (status, failed_stage) == ("FAILED", expected_stage) and "restart" in last_error
    with test_db.session_factory() as s:
        assert all(j.status == "failed" for j in jobs_repo.list_by_document(s, doc_id))
    assert ("PROCESSING", "FAILED") in _assert_transitions_valid(test_db.session_factory, doc_id)
    assert _retry_start(test_db, doc_id) == expected_stage  # Retry resumes at failed_stage (Req 23.10)
    assert _doc(test_db, doc_id)[0] == "PROCESSING"
    assert ("FAILED", "PROCESSING") in _assert_transitions_valid(test_db.session_factory, doc_id)


def test_1b_queued_job_on_pending_document_is_requeued_and_stays_pending(test_db):
    doc_id, job_id = _make(test_db, 1, "PENDING", "queued")
    result, ran = _sweep(test_db)
    assert ran == [job_id] and result["requeued"] == [job_id]
    assert _doc(test_db, doc_id) == ("PENDING", None, None)
    with test_db.session_factory() as s:
        assert jobs_repo.get(s, job_id).status == "queued"
    assert _assert_transitions_valid(test_db.session_factory, doc_id) == []


# ---- 4a / 4b: OCR outcomes -------------------------------------------------------------------------------------

def test_4a_no_page_rendered_fails_at_preprocessing_original_kept_retry_resumes_there(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, b"%PDF-1.4 not a real pdf", pages=2)
    _run(test_db, tmp_path, job_id, FakeOcrEngine())
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "preprocessing", None)
    assert d.last_error and j.status == "failed"
    assert (tmp_path / d.file_path).exists()
    assert _retry_start(test_db, doc_id) == "preprocessing"
    assert _assert_transitions_valid(test_db.session_factory, doc_id) == [
        ("PENDING", "PROCESSING"), ("PROCESSING", "FAILED"), ("FAILED", "PROCESSING"),
    ]


def test_4a_every_ocr_page_fails_fails_at_ocr_original_kept_retry_resumes_there(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    _run(test_db, tmp_path, job_id,
         FakeOcrEngine({1: FakeOcrEngine.failed(1, "boom"), 2: FakeOcrEngine.failed(2, "boom")}))
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "ocr", None)
    assert d.last_error and j.status == "failed" and (tmp_path / d.file_path).exists()
    assert [r.status for r in rows] == ["failed", "failed"]
    assert _retry_start(test_db, doc_id) == "ocr"
    _assert_transitions_valid(test_db.session_factory, doc_id)


def test_4b_some_pages_failed_run_continues_and_failed_pages_show_their_error(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    _run(test_db, tmp_path, job_id,
         FakeOcrEngine({1: FakeOcrEngine.failed(1, "page one broke")}, default_text="ok"))
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.last_error) == ("NEEDS_REVIEW", None, None) and j.status == "succeeded"
    assert [r.status for r in rows] == ["failed", "completed"]
    assert "page one broke" in rows[0].error_details and rows[1].error_details is None
    _assert_transitions_valid(test_db.session_factory, doc_id)


# ---- 7a / 7b: watchdog and stage timeout -----------------------------------------------------------------------

def test_7a_stuck_job_is_failed_by_watchdog_at_running_stage_and_retry_resumes_there(test_db):
    runner, wd, clock, [(doc_id, job_id)], _, _ = _watchdog_env(test_db)
    with test_db.session_factory() as s:
        jobs_repo.update_progress(s, job_id, current_stage="ocr", heartbeat_at=clock.now())
        s.commit()
    clock.advance(10_000)
    assert wd.tick() == [job_id]
    runner.shutdown()
    with test_db.session_factory() as s:
        d, j = s.get(Document, doc_id), jobs_repo.get(s, job_id)
        assert (d.status, d.failed_stage) == ("FAILED", "ocr") and d.last_error
        assert j.status == "failed"
    assert ("PROCESSING", "FAILED") in _assert_transitions_valid(test_db.session_factory, doc_id)
    assert _retry_start(test_db, doc_id) == "ocr"


def test_7b_stage_timeout_on_every_attempt_ends_failed_with_that_stage(test_db):
    from tests.integration.test_stage_executor import _setup, _state

    runner, ex, claimed, clock, doc_id, job_id = _setup(test_db)

    def always_times_out(timeout):
        raise StageTimeout("stage too slow")

    res = ex.run_stage_with_retry(claimed, "ocr", always_times_out, 30)
    runner.shutdown()
    assert res.status == "failed"
    status, stage, err, jstatus, _jerr, progress = _state(test_db, doc_id, job_id)
    assert (status, stage, jstatus) == ("FAILED", "ocr", "failed")
    assert "stage too slow" in err and progress["ocr"]["attempts"] == 4
    assert _assert_transitions_valid(test_db.session_factory, doc_id)[-1] == ("PROCESSING", "FAILED")
    assert _retry_start(test_db, doc_id) == "ocr"


# ---- 6 / 8 / 9: API scenarios ----------------------------------------------------------------------------------

def test_6_queue_full_is_429_and_nothing_is_stored(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    first = _uploaded(c, factory)
    c.app.state.settings.MAX_QUEUED_JOBS = 1
    with factory() as s:  # one queued job on another document fills the queue
        from app.repositories import documents_repo

        other = documents_repo.create(
            s, original_filename="q.pdf", file_path="uploads/q.pdf", file_hash="hq",
            mime_type="application/pdf", file_size=1,
        )
        jobs_repo.create(s, document_id=other.id, start_stage="preprocessing")
        s.commit()
        docs, jobs = s.query(Document).count(), s.query(ProcessingJob).count()
    data_dir = c.app.state.settings.DATA_DIR
    files_before = sorted(p for p in data_dir.rglob("*") if p.is_file() and p.suffix in {".pdf", ".png"})
    r = c.post("/api/documents/upload", files={"file": ("n.pdf", _pdf() + b"\n% different bytes")})
    assert r.status_code == 429 and r.json()["error"]["code"] == "QUEUE_FULL"
    assert "MAX_QUEUED_JOBS" in r.text
    with factory() as s:
        assert (s.query(Document).count(), s.query(ProcessingJob).count()) == (docs, jobs)
    assert sorted(p for p in data_dir.rglob("*") if p.is_file() and p.suffix in {".pdf", ".png"}) == files_before
    assert first
    _assert_transitions_valid(factory)


def test_8_delete_while_processing_is_409_and_nothing_removed(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    _set_status(factory, doc_id, "PROCESSING")
    with factory() as s:
        d = s.get(Document, doc_id)
        upload = c.app.state.settings.DATA_DIR / d.file_path
        ocr_rows = s.query(OcrResult).filter_by(document_id=doc_id).count()
        audits = s.query(AuditLog).count()
    r = c.delete(f"/api/documents/{doc_id}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT" and "PROCESSING" in r.text
    assert upload.exists()
    with factory() as s:
        assert s.get(Document, doc_id).status == "PROCESSING"
        assert s.query(OcrResult).filter_by(document_id=doc_id).count() == ocr_rows
        assert s.query(AuditLog).count() == audits
    _assert_transitions_valid(factory, doc_id)


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "COMPLETED", "NEEDS_REVIEW", "APPROVED"])
def test_9_retry_on_non_failed_status_is_409_naming_status(ctx, status):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    _set_status(factory, doc_id, status)
    with factory() as s:
        jobs, audits = s.query(ProcessingJob).count(), s.query(AuditLog).count()
    r = c.post(f"/api/documents/{doc_id}/retry")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT" and status in r.text
    with factory() as s:
        d = s.get(Document, doc_id)
        assert (d.status, d.failed_stage, d.last_error) == (status, None, None)
        assert (s.query(ProcessingJob).count(), s.query(AuditLog).count()) == (jobs, audits)
    _assert_transitions_valid(factory, doc_id)
