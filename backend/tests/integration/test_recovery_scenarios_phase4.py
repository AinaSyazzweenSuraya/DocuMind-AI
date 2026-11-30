"""Phase 4 recovery scenarios (task 32.8; design 23; Req 23.14, 8.14, 7.6, 6.7).

3b (invalid extraction -> NEEDS_REVIEW, corrected through POST /review -> APPROVED), a ``validation_failed`` run
(review keeps NEEDS_REVIEW while a rule still fails, approves once it passes), POST /validate moving COMPLETED to
NEEDS_REVIEW, 409 on POST /validate without an extraction, and scenario 9 (POST /review outside NEEDS_REVIEW).
Every case asserts status and fields and that each observed ``audit_log`` transition is an edge of ``TRANSITIONS``.

Detailed coverage elsewhere: tests/api/test_review_endpoints.py, tests/api/test_validate_endpoint.py,
tests/integration/test_validation_stage.py. Re-extraction of 3b is covered by test_recovery_scenarios_phase3.py.
"""
from __future__ import annotations

import pytest

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from app.repositories import extraction_records_repo
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import ExtractionOutcome
from app.services.ai.validate import ValidationRuleResult
from tests.api.test_extract_endpoint import _set as _set_doc
from tests.api.test_ocr_and_job_endpoints import _uploaded, ctx  # noqa: F401
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, FakeValidator, pipeline_stages
from tests.integration.test_recovery_scenarios_phase3 import _INVALID, _assert_transitions_valid

INVOICE = {
    "invoice_number": "INV-1", "invoice_date": "2024-01-31", "vendor_name": "Acme",
    "total_amount": "10.00", "currency": "USD",
}
_FAIL = [ValidationRuleResult("required_fields", True), ValidationRuleResult("total_sum", False, "mismatch")]


def _app(ctx, monkeypatch, extractor=None, validator=None):  # noqa: F811
    import tests.api.test_ocr_and_job_endpoints as base

    extractor = extractor or FakeExtractor()
    validator = validator or FakeValidator()
    classifier = FakeClassifier(ClassificationResult("invoice", 0.95))
    monkeypatch.setattr(base, "pipeline_stages", lambda ocr: pipeline_stages(
        ocr, classifier=classifier, extractor=extractor, validator=validator))
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    return c, factory, _uploaded(c, factory), validator


def _doc(factory, doc_id):
    with factory() as s:
        d = s.get(Document, doc_id)
        return d.status, d.review_reason, d.failed_stage, d.last_error


def _count(factory, model):
    with factory() as s:
        return s.query(model).count()


def _rules(factory, doc_id):
    with factory() as s:
        return sorted((v.validation_rule, v.result) for v in s.query(ValidationResult).filter_by(document_id=doc_id))


# ---- 3b: extraction_invalid corrected through POST /review ----------------------------------------------------

def test_3b_extraction_invalid_corrected_through_review_reaches_approved(ctx, monkeypatch):  # noqa: F811
    c, factory, doc_id, _ = _app(ctx, monkeypatch, extractor=FakeExtractor(_INVALID))
    assert _doc(factory, doc_id) == ("NEEDS_REVIEW", "extraction_invalid", None, None)
    r = c.post(f"/api/documents/{doc_id}/review", json={"reviewer_status": "corrected", "corrected_json": INVOICE})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED" and r.json()["remaining_failures"] == []
    assert _doc(factory, doc_id)[0] == "APPROVED"
    with factory() as s:  # extraction_records is never rewritten by a review (Req 8.10)
        assert [x.extraction_status for x in extraction_records_repo.list_by_document(s, doc_id)] == ["invalid"]
        rec = s.query(ReviewRecord).filter_by(document_id=doc_id).one()
        assert (rec.reviewer_status, rec.corrected_json) == ("corrected", INVOICE)
    seen = _assert_transitions_valid(factory, doc_id)
    assert ("PROCESSING", "NEEDS_REVIEW") in seen and ("NEEDS_REVIEW", "APPROVED") in seen


# ---- validation_failed run, then review ---------------------------------------------------------------------

def test_validation_failed_run_stays_needs_review_until_rules_pass_then_approves(ctx, monkeypatch):  # noqa: F811
    c, factory, doc_id, validator = _app(ctx, monkeypatch, validator=FakeValidator(list(_FAIL)))
    assert _doc(factory, doc_id) == ("NEEDS_REVIEW", "validation_failed", None, None)
    assert _rules(factory, doc_id) == [("required_fields", "pass"), ("total_sum", "fail")]
    body = {"reviewer_status": "corrected", "corrected_json": INVOICE}
    r = c.post(f"/api/documents/{doc_id}/review", json=body)
    assert r.status_code == 200 and r.json()["status"] == "NEEDS_REVIEW"
    assert [f["validation_rule"] for f in r.json()["remaining_failures"]] == ["total_sum"]
    assert _doc(factory, doc_id)[:2] == ("NEEDS_REVIEW", "validation_failed")
    validator.results = [ValidationRuleResult("required_fields", True), ValidationRuleResult("total_sum", True)]
    r = c.post(f"/api/documents/{doc_id}/review", json=body)
    assert r.status_code == 200 and r.json()["status"] == "APPROVED" and r.json()["remaining_failures"] == []
    assert _doc(factory, doc_id)[0] == "APPROVED"
    assert _rules(factory, doc_id) == [("required_fields", "pass"), ("total_sum", "pass")]
    assert _count(factory, ReviewRecord) == 2
    seen = _assert_transitions_valid(factory, doc_id)
    assert ("PROCESSING", "NEEDS_REVIEW") in seen and ("NEEDS_REVIEW", "APPROVED") in seen


# ---- POST /validate moves COMPLETED to NEEDS_REVIEW ----------------------------------------------------------

def test_validate_endpoint_moves_completed_to_needs_review(ctx, monkeypatch):  # noqa: F811
    c, factory, doc_id, validator = _app(ctx, monkeypatch)
    assert _doc(factory, doc_id) == ("COMPLETED", None, None, None)
    assert _rules(factory, doc_id) == [("required_fields", "pass")]
    validator.results = list(_FAIL)
    r = c.post(f"/api/documents/{doc_id}/validate")
    assert r.status_code == 200
    assert {(x["validation_rule"], x["result"]) for x in r.json()} == {("required_fields", "pass"), ("total_sum", "fail")}
    assert _doc(factory, doc_id) == ("NEEDS_REVIEW", "validation_failed", None, None)
    assert _rules(factory, doc_id) == [("required_fields", "pass"), ("total_sum", "fail")]
    seen = _assert_transitions_valid(factory, doc_id)
    assert ("COMPLETED", "NEEDS_REVIEW") in seen


# ---- POST /validate without an extraction ---------------------------------------------------------------------

def test_validate_without_extraction_is_409_and_changes_nothing(ctx, monkeypatch):  # noqa: F811
    c, factory, doc_id, validator = _app(ctx, monkeypatch)
    with factory() as s:
        for rec in extraction_records_repo.list_by_document(s, doc_id):
            s.delete(rec)
        s.commit()
    validator.calls.clear()
    before = (_doc(factory, doc_id), _rules(factory, doc_id), _count(factory, AuditLog))
    r = c.post(f"/api/documents/{doc_id}/validate")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"
    assert r.json()["error"]["message"] == "no extraction available"
    assert (_doc(factory, doc_id), _rules(factory, doc_id), _count(factory, AuditLog)) == before
    assert validator.calls == []
    _assert_transitions_valid(factory, doc_id)


# ---- 9: POST /review outside NEEDS_REVIEW -----------------------------------------------------------------------

@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "APPROVED"])
def test_9_review_outside_needs_review_is_409_naming_status_nothing_stored(ctx, monkeypatch, status):  # noqa: F811
    c, factory, doc_id, _ = _app(ctx, monkeypatch)
    _set_doc(factory, doc_id, status, "invoice")

    def snap():
        with factory() as s:
            d = s.get(Document, doc_id)
            return (d.status, d.document_type, d.review_reason, d.failed_stage, _count(factory, ReviewRecord),
                    _count(factory, AuditLog), _rules(factory, doc_id))

    before = snap()
    r = c.post(f"/api/documents/{doc_id}/review", json={"reviewer_status": "corrected", "corrected_json": INVOICE})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT" and status in r.json()["error"]["message"]
    assert snap() == before and before[4] == 0
    # the setup helper writes the status directly, so only the pipeline's own audit rows exist
    assert ("NEEDS_REVIEW", "APPROVED") not in _assert_transitions_valid(factory, doc_id)
