"""Startup sweep (task 16.8, Req 23.3)."""
from types import SimpleNamespace

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.repositories import documents_repo, jobs_repo
from app.services.job_runner import JobRunner
from app.services.status_service import Status, StatusTransitionService


def _make(db, n, status, job=None, current_stage=None, progress=None, start="preprocessing"):
    with db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
            mime_type="application/pdf", file_size=1,
        )
        svc = StatusTransitionService()
        if status != "PENDING":
            svc.transition(s, d.id, Status.PROCESSING, actor="api")
            if status == "FAILED":
                svc.transition(s, d.id, Status.FAILED, actor="worker", failed_stage="ocr", last_error="x")
            elif status == "COMPLETED":
                svc.transition(s, d.id, Status.COMPLETED, actor="worker")
            elif status == "NEEDS_REVIEW":
                svc.transition(s, d.id, Status.NEEDS_REVIEW, actor="worker", review_reason="low_confidence")
            elif status == "APPROVED":
                svc.transition(s, d.id, Status.NEEDS_REVIEW, actor="worker", review_reason="low_confidence")
                svc.transition(s, d.id, Status.APPROVED, actor="user")
        job_id = None
        if job:
            j = jobs_repo.create(s, document_id=d.id, start_stage=start)
            jobs_repo.update_progress(
                s, j.id, status=job, current_stage=current_stage, stage_progress=progress or {}
            )
            job_id = j.id
        s.commit()
        return d.id, job_id


def _sweep(db):
    ran = []
    runner = JobRunner(db.session_factory, SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=60))
    runner.enqueue = ran.append  # record submissions; a real claim would move the Document to PROCESSING
    result = runner.startup_sweep()
    runner.shutdown(wait=True)
    return result, ran


def _doc(db, doc_id):
    with db.session_factory() as s:
        d = documents_repo.get(s, doc_id)
        return d.status, d.failed_stage, d.last_error


def test_sweep_all_combinations(test_db):
    running, rj = _make(test_db, 1, "PROCESSING", "running", current_stage="ocr")
    queued_proc, qj = _make(test_db, 2, "PROCESSING", "queued", start="ocr")
    no_job, _ = _make(test_db, 3, "PROCESSING")
    pending, pj = _make(test_db, 4, "PENDING", "queued")
    untouched = {s: _make(test_db, 10 + i, s)[0] for i, s in
                 enumerate(("COMPLETED", "APPROVED", "NEEDS_REVIEW", "FAILED"))}
    # PROCESSING with only a finished job: the last stage in its stage_progress is used
    d3 = _make(test_db, 5, "PROCESSING", "failed", progress={"preprocessing": {}, "ocr": {}})[0]

    result, ran = _sweep(test_db)

    assert _doc(test_db, running)[:2] == ("FAILED", "ocr")
    assert "restart" in _doc(test_db, running)[2]
    assert _doc(test_db, queued_proc)[:2] == ("FAILED", "ocr")
    assert _doc(test_db, no_job)[:2] == ("FAILED", "preprocessing")
    assert _doc(test_db, d3)[:2] == ("FAILED", "ocr")
    assert _doc(test_db, pending)[0] == "PENDING"
    assert ran == [pj] and result["requeued"] == [pj]
    for status, doc_id in untouched.items():
        assert _doc(test_db, doc_id)[0] == status
    with test_db.session_factory() as s:
        assert jobs_repo.get(s, rj).status == "failed"
        assert jobs_repo.get(s, rj).error_details == "Interrupted by backend restart"
        assert jobs_repo.get(s, qj).status == "failed"
        audits = s.scalars(select(AuditLog).where(AuditLog.new_state == "FAILED", AuditLog.actor == "system")).all()
        assert {a.document_id for a in audits} == {running, queued_proc, no_job, d3}


def test_swept_document_is_retried_successfully(test_db, tmp_path):
    from sqlalchemy import text

    from app.services import retry_service
    from tests.fixtures.fakes import FakeOcrEngine, make_pdf_bytes
    from tests.integration.test_pipeline import _run, _snap, _upload

    # Preprocess for real (OCR down), then simulate a crash mid-OCR: PROCESSING + a running job at "ocr".
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    _run(test_db, tmp_path, job_id, FakeOcrEngine({1: RuntimeError("down"), 2: RuntimeError("down")}))
    with test_db.session_factory() as s:
        s.execute(text("UPDATE documents SET status='PROCESSING', failed_stage=NULL, last_error=NULL WHERE id=:i"),
                  {"i": doc_id})
        s.execute(text("UPDATE processing_jobs SET status='running', current_stage='ocr' WHERE id=:i"), {"i": job_id})
        s.commit()

    _sweep(test_db)
    assert _doc(test_db, doc_id)[:2] == ("FAILED", "ocr")

    with test_db.session_factory() as s:
        retry = retry_service.start_retry(s, doc_id)
        s.commit()
        retry_id, start = retry.id, retry.start_stage
    assert start == "ocr"
    engine = FakeOcrEngine(default_text="again")
    _run(test_db, tmp_path, retry_id, engine)
    d, j, rows = _snap(test_db, doc_id, retry_id)
    assert d.status == "NEEDS_REVIEW" and j.status == "succeeded"
    assert [r.extracted_text for r in rows] == ["again", "again"]
    assert "preprocessing" not in j.stage_progress
