"""POST /api/documents/{id}/review and GET /api/review-queue (task 32.4; Req 8.1, 8.3, 8.5, 8.14)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.review_record import ReviewRecord
from tests.api.test_ocr_and_job_endpoints import _uploaded, ctx  # noqa: F401  (fixture re-export)
from tests.fixtures.fakes import FakeOcrEngine

INVOICE = {
    "invoice_number": "INV-1", "invoice_date": "2024-01-31", "vendor_name": "Acme",
    "total_amount": "10.00", "currency": "USD",
}


def _setup(ctx, status="NEEDS_REVIEW", doc_type="invoice"):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    with factory() as s:
        s.execute(
            text("UPDATE documents SET status=:st, document_type=:t WHERE id=:i"),
            {"st": status, "t": doc_type, "i": doc_id},
        )
        s.add(ExtractionRecord(
            id=f"x-{doc_id}", document_id=doc_id, document_type="invoice", extracted_json=INVOICE,
            extraction_model="m", extraction_status="succeeded",
        ))
        s.commit()
    return c, factory, doc_id


def _reviews(factory):
    with factory() as s:
        return s.query(ReviewRecord).count()


def test_review_approves_and_returns_review_fields(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx)
    r = c.post(f"/api/documents/{doc_id}/review", json={"reviewer_status": "approved"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "APPROVED" and body["remaining_failures"] == []
    assert body["reviewer_status"] == "approved" and body["id"] and body["reviewed_at"]
    assert _reviews(factory) == 1
    with factory() as s:
        assert s.get(Document, doc_id).status == "APPROVED"


def test_review_404(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine())
    r = c.post("/api/documents/nope/review", json={"reviewer_status": "approved"})
    assert r.status_code == 404 and _reviews(factory) == 0


def test_review_409_names_status_and_stores_nothing(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx, status="COMPLETED")
    for payload in ({"reviewer_status": "approved"}, {"bogus": 1}):
        r = c.post(f"/api/documents/{doc_id}/review", json=payload)
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "CONFLICT"
        assert "COMPLETED" in r.json()["error"]["message"]
    assert _reviews(factory) == 0


def test_review_422_validation_error_with_fields(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx)
    r = c.post(f"/api/documents/{doc_id}/review", json={"reviewer_status": "nope"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "reviewer_status" in err["fields"]
    r = c.post(
        f"/api/documents/{doc_id}/review",
        json={"reviewer_status": "corrected", "corrected_json": {"invoice_number": "X"}},
    )
    assert r.status_code == 422 and r.json()["error"]["fields"]
    r = c.post(f"/api/documents/{doc_id}/review", content=b"not json")
    assert r.status_code == 422
    assert _reviews(factory) == 0


def test_review_queue_order_paging_and_filter(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine())
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    with factory() as s:
        for i in range(52):
            s.add(Document(
                id=f"d{i:03d}", original_filename=f"f{i}.pdf", file_path=f"p{i}", file_hash=f"h{i}",
                mime_type="application/pdf", file_size=1, status="NEEDS_REVIEW",
                review_reason="low_confidence", escalated=i % 2, uploaded_at=base + timedelta(minutes=i), updated_at=base,
            ))
        s.add(Document(
            id="other", original_filename="o.pdf", file_path="po", file_hash="ho",
            mime_type="application/pdf", file_size=1, status="COMPLETED", uploaded_at=base, updated_at=base,
        ))
        s.commit()
    p1 = c.get("/api/review-queue").json()
    assert [d["id"] for d in p1] == [f"d{i:03d}" for i in range(50)]
    assert all(d["status"] == "NEEDS_REVIEW" and "escalated" in d and "review_reason" in d for d in p1)
    p2 = c.get("/api/review-queue", params={"page": 2}).json()
    assert [d["id"] for d in p2] == ["d050", "d051"]
    assert c.get("/api/review-queue", params={"page": 3}).json() == []
    r = c.get("/api/review-queue", params={"page": 0})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
