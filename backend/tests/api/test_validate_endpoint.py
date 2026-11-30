"""POST /api/documents/{id}/validate (task 31.2; Req 7.1, 7.2, 7.10, 7.11)."""
from sqlalchemy import text

from app.models.extraction_record import ExtractionRecord
from app.models.validation_result import ValidationResult
from tests.api.test_ocr_and_job_endpoints import _uploaded, ctx  # noqa: F401  (fixture re-export)
from tests.fixtures.fakes import FakeOcrEngine

INVOICE = {
    "invoice_number": "INV-1", "invoice_date": "2024-01-31", "vendor_name": "Acme",
    "total_amount": "10.00", "currency": "USD",
}


def _setup(ctx, doc_type="invoice", extracted=INVOICE):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    with factory() as s:
        s.execute(
            text("UPDATE documents SET status='COMPLETED', document_type=:t WHERE id=:i"),
            {"t": doc_type, "i": doc_id},
        )
        if extracted is not None:
            s.add(ExtractionRecord(
                id=f"x-{doc_id}", document_id=doc_id, document_type="invoice", extracted_json=extracted,
                extraction_model="m", extraction_status="succeeded",
            ))
        s.commit()
    return c, factory, doc_id


def _count(factory):
    with factory() as s:
        return s.query(ValidationResult).count()


def test_validate_returns_rule_list_and_repeat_is_identical(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx)
    r1 = c.post(f"/api/documents/{doc_id}/validate")
    assert r1.status_code == 200
    body = r1.json()
    assert body and all(set(x) == {"validation_rule", "result", "details"} for x in body)
    assert {x["result"] for x in body} <= {"pass", "fail"}
    n = _count(factory)
    assert n == len(body)
    r2 = c.post(f"/api/documents/{doc_id}/validate")
    assert r2.json() == body and _count(factory) == n


def test_validate_404_creates_nothing(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine())
    r = c.post("/api/documents/nope/validate")
    assert r.status_code == 404 and _count(factory) == 0


def test_validate_409_no_extraction(ctx):  # noqa: F811
    c, factory, doc_id = _setup(ctx, extracted=None)
    r = c.post(f"/api/documents/{doc_id}/validate")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CONFLICT"
    assert r.json()["error"]["message"] == "no extraction available"
    assert _count(factory) == 0


def test_validate_unclassified_is_422_not_eligible(ctx):  # noqa: F811
    for doc_type in ("unclassified", None):
        c, factory, doc_id = _setup(ctx, doc_type=doc_type)
        r = c.post(f"/api/documents/{doc_id}/validate")
        assert r.status_code == 422 and r.json()["error"]["code"] == "DOCUMENT_NOT_ELIGIBLE"
        assert _count(factory) == 0
