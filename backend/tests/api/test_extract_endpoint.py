"""POST /api/documents/{id}/extract and the NEEDS_REVIEW document_type override (tasks 25.1, 25.2)."""
import time

import pytest
from sqlalchemy import text

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from tests.api.test_ocr_and_job_endpoints import _uploaded, ctx  # noqa: F401  (fixture re-export)
from tests.fixtures.fakes import FakeOcrEngine


def _set(factory, doc_id, status, doc_type, reason=None):
    with factory() as s:
        s.execute(
            text(
                "UPDATE documents SET status=:s, document_type=:t, review_reason=:r, "
                "classification_confidence=0.4, failed_stage=:g, last_error=:e WHERE id=:i"
            ),
            {
                "s": status, "t": doc_type, "r": reason, "i": doc_id,
                "g": "ocr" if status == "FAILED" else None, "e": "boom" if status == "FAILED" else None,
            },
        )
        s.commit()


def _snapshot(factory, doc_id):
    with factory() as s:
        d = s.get(Document, doc_id)
        return (
            d.status, d.document_type, d.classification_confidence, d.review_reason,
            s.query(ProcessingJob).count(), s.query(AuditLog).count(),
        )


def _setup(ctx, status, doc_type, reason=None):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    _set(factory, doc_id, status, doc_type, reason)
    return c, factory, doc_id


def test_extract_202_fast_creates_extraction_job(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx, "COMPLETED", "invoice")
    start = time.monotonic()
    r = c.post(f"/api/documents/{doc_id}/extract")
    assert time.monotonic() - start < 1.0
    assert r.status_code == 202
    body = r.json()
    assert set(body) == {"job_id", "status", "job_status"}
    assert body["status"] == "PROCESSING" and body["job_status"] == "queued"
    with factory() as s:
        assert s.get(ProcessingJob, body["job_id"]).start_stage == "extraction"
        assert s.query(AuditLog).filter_by(document_id=doc_id, reason="extract").count() == 1


def test_extract_404(ctx):  # noqa: F811
    c, _ = ctx(FakeOcrEngine())
    assert c.post("/api/documents/nope/extract").status_code == 404


@pytest.mark.parametrize("doc_type", ["unclassified", None])
def test_extract_422_not_eligible_changes_nothing(ctx, doc_type):  # noqa: F811
    c, factory, doc_id = _setup(ctx, "NEEDS_REVIEW", doc_type, "unclassified")
    before = _snapshot(factory, doc_id)
    r = c.post(f"/api/documents/{doc_id}/extract")
    assert r.status_code == 422 and r.json()["error"]["code"] == "DOCUMENT_NOT_ELIGIBLE"
    assert _snapshot(factory, doc_id) == before


@pytest.mark.parametrize("status", ["PROCESSING"])
def test_extract_409_names_status_and_changes_nothing(ctx, status):  # noqa: F811
    c, factory, doc_id = _setup(ctx, status, "invoice")
    before = _snapshot(factory, doc_id)
    r = c.post(f"/api/documents/{doc_id}/extract")
    assert r.status_code == 409 and status in r.json()["error"]["message"]
    assert _snapshot(factory, doc_id) == before


def test_override_success_records_audit_clears_reason_and_uses_new_type(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx, "NEEDS_REVIEW", "unclassified", "unclassified")
    r = c.post(f"/api/documents/{doc_id}/extract", json={"document_type": "receipt"})
    assert r.status_code == 202
    with factory() as s:
        d = s.get(Document, doc_id)
        assert d.document_type == "receipt" and d.review_reason is None
        assert d.classification_confidence is None
        rows = s.query(AuditLog).filter_by(document_id=doc_id).all()
        override = [a for a in rows if (a.details or {}).get("event") == "document_type_override"]
        assert len(override) == 1
        assert override[0].reason == "reviewer override"
        assert override[0].details["previous_type"] == "unclassified" and override[0].details["new_type"] == "receipt"
        trans = [a for a in rows if a.previous_state == "NEEDS_REVIEW" and a.new_state == "PROCESSING"]
        assert len(trans) == 1 and trans[0].details["cleared"]["review_reason"] == "unclassified"
        assert s.get(ProcessingJob, r.json()["job_id"]).start_stage == "extraction"


def test_no_override_on_needs_review_is_plain_reextraction(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx, "NEEDS_REVIEW", "contract", "extraction_invalid")
    assert c.post(f"/api/documents/{doc_id}/extract").status_code == 202
    with factory() as s:
        d = s.get(Document, doc_id)
        assert d.document_type == "contract" and d.review_reason is None
        assert not [a for a in s.query(AuditLog).filter_by(document_id=doc_id)
                    if (a.details or {}).get("event") == "document_type_override"]


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "APPROVED"])
def test_override_409_from_other_statuses(ctx, status):  # noqa: F811
    c, factory, doc_id = _setup(ctx, status, "invoice")
    before = _snapshot(factory, doc_id)
    r = c.post(f"/api/documents/{doc_id}/extract", json={"document_type": "receipt"})
    assert r.status_code == 409 and status in r.json()["error"]["message"]
    assert _snapshot(factory, doc_id) == before


@pytest.mark.parametrize("value", ["unclassified", "memo", 5])
def test_override_invalid_value_422_names_field(ctx, value):  # noqa: F811
    c, factory, doc_id = _setup(ctx, "NEEDS_REVIEW", "invoice", "low_confidence")
    before = _snapshot(factory, doc_id)
    r = c.post(f"/api/documents/{doc_id}/extract", json={"document_type": value})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR" and "document_type" in r.json()["error"]["fields"]
    assert _snapshot(factory, doc_id) == before


def test_override_failure_inside_transaction_rolls_everything_back(ctx, monkeypatch):  # noqa: F811
    c, factory, doc_id = _setup(ctx, "NEEDS_REVIEW", "unclassified", "unclassified")
    before = _snapshot(factory, doc_id)

    def boom(*a, **k):
        raise RuntimeError("injected")

    monkeypatch.setattr("app.api.routes_documents.job_service.create_and_enqueue", boom)
    r = c.post(f"/api/documents/{doc_id}/extract", json={"document_type": "invoice"})
    assert r.status_code == 500
    assert _snapshot(factory, doc_id) == before


def test_extraction_uses_the_override_types_schema_end_to_end(ctx, monkeypatch):  # noqa: F811
    import tests.api.test_ocr_and_job_endpoints as base
    from app.repositories import extraction_records_repo
    from tests.api.test_ocr_and_job_endpoints import _wait_terminal
    from tests.fixtures.fakes import FakeExtractor, pipeline_stages

    fake = FakeExtractor()
    monkeypatch.setattr(base, "pipeline_stages", lambda ocr: pipeline_stages(ocr, extractor=fake))
    c, factory, doc_id = _setup(ctx, "NEEDS_REVIEW", "invoice", "low_confidence")
    r = c.post(f"/api/documents/{doc_id}/extract", json={"document_type": "contract"})
    assert r.status_code == 202
    _wait_terminal(factory, doc_id)
    assert [call[1] for call in fake.calls] == ["contract"]
    with factory() as s:
        assert s.get(Document, doc_id).document_type == "contract"
        records = extraction_records_repo.list_by_document(s, doc_id)
        assert [rec.document_type for rec in records] == ["contract"]
