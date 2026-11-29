"""POST /api/documents/{id}/retry (task 16.18; design 3.5.1)."""
import time

import pytest
from sqlalchemy import text

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from tests.api.test_ocr_and_job_endpoints import _uploaded, ctx  # noqa: F401  (fixture re-export)
from tests.fixtures.fakes import FakeOcrEngine


def _fail(factory, doc_id, stage="ocr", error="boom"):
    with factory() as s:
        s.execute(
            text("UPDATE documents SET status='FAILED', review_reason=NULL, failed_stage=:g, last_error=:e WHERE id=:i"),
            {"g": stage, "e": error, "i": doc_id},
        )
        s.commit()


def test_retry_202_fast_clears_failure_fields_and_matches_ocr_shape(ctx):  # noqa: F811
    ocr = FakeOcrEngine(default_text="hi")
    c, factory = ctx(ocr)
    doc_id = _uploaded(c, factory)
    _fail(factory, doc_id)
    ocr.delays = {1: 1.5}
    start = time.monotonic()
    r = c.post(f"/api/documents/{doc_id}/retry")
    assert time.monotonic() - start < 1.0
    assert r.status_code == 202
    body = r.json()
    assert set(body) == {"job_id", "status", "job_status"}
    assert body["status"] == "PROCESSING" and body["job_status"] == "queued"
    with factory() as s:
        doc = s.get(Document, doc_id)
        assert doc.status == "PROCESSING"
        assert doc.failed_stage is None and doc.last_error is None
        row = (
            s.query(AuditLog)
            .filter_by(document_id=doc_id, previous_state="FAILED", new_state="PROCESSING")
            .one()
        )
        assert row.reason == "retry" and row.failed_stage is None
        job = s.get(ProcessingJob, body["job_id"])
        assert job.start_stage == "ocr"
    ocr_body = c.post(f"/api/documents/{doc_id}/ocr")
    assert ocr_body.status_code == 409  # still PROCESSING; shape comparison is on a settled document below


def test_retry_response_shape_equals_ocr(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    ocr = c.post(f"/api/documents/{doc_id}/ocr").json()
    from tests.api.test_ocr_and_job_endpoints import _wait_terminal

    _wait_terminal(factory, doc_id)
    _fail(factory, doc_id)
    retry = c.post(f"/api/documents/{doc_id}/retry").json()
    assert set(retry) == set(ocr)
    assert (retry["status"], retry["job_status"]) == (ocr["status"], ocr["job_status"])


def test_retry_404(ctx):  # noqa: F811
    c, _ = ctx(FakeOcrEngine())
    assert c.post("/api/documents/nope/retry").status_code == 404


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "NEEDS_REVIEW", "APPROVED", "COMPLETED"])
def test_retry_409_names_status_and_changes_nothing(ctx, status):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    with factory() as s:
        s.execute(text("UPDATE documents SET status=:s WHERE id=:i"), {"s": status, "i": doc_id})
        s.commit()
        jobs = s.query(ProcessingJob).count()
        audits = s.query(AuditLog).count()
    r = c.post(f"/api/documents/{doc_id}/retry")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CONFLICT" and status in r.text
    with factory() as s:
        assert s.get(Document, doc_id).status == status
        assert s.query(ProcessingJob).count() == jobs
        assert s.query(AuditLog).count() == audits


@pytest.mark.parametrize("actor", ["sweep", "watchdog"])
def test_retry_accepts_documents_failed_by_sweep_or_watchdog(ctx, actor):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    _fail(factory, doc_id, stage="preprocessing", error=f"failed by {actor}")
    r = c.post(f"/api/documents/{doc_id}/retry")
    assert r.status_code == 202
    with factory() as s:
        assert s.get(ProcessingJob, r.json()["job_id"]).start_stage == "preprocessing"
