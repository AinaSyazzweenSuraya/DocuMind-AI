"""Duplicate rule and SqlDuplicateLookup (task 30.4; Req 7.3, 7.4, 7.8, 7.9)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.repositories import documents_repo, extraction_records_repo, review_records_repo
from app.repositories.duplicate_lookup_repo import SqlDuplicateLookup
from app.services.ai.validate import RuleBasedValidator

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
INV = {"vendor_name": "Acme Corp", "invoice_number": "INV-1", "total_amount": "100.00"}


def _doc(s, n, dtype="invoice", data=None, minutes=0, uid=None):
    d = documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
        mime_type="application/pdf", file_size=1, id=uid,
    )
    d.document_type = dtype
    d.uploaded_at = T0 + timedelta(minutes=minutes)
    if data is not None:
        extraction_records_repo.create(
            s, document_id=d.id, document_type=dtype, extraction_model="m",
            extraction_status="succeeded", extracted_json=data,
        )
    s.flush()
    return d


def _dup(test_db, doc, dtype, data):
    v = RuleBasedValidator(SqlDuplicateLookup(test_db.session_factory))
    return {r.rule_name: r for r in v.validate(doc.id, dtype, data)}["duplicate"]


def test_later_fails_earlier_passes(test_db):
    with test_db.session_factory() as s:
        a = _doc(s, 1, data=INV, minutes=0)
        b = _doc(s, 2, data=INV, minutes=1)
        s.commit()
    assert _dup(test_db, b, "invoice", INV).passed is False
    assert _dup(test_db, a, "invoice", INV).passed is True


def test_same_timestamp_ties_broken_by_id(test_db):
    with test_db.session_factory() as s:
        a = _doc(s, 1, data=INV, uid="a")
        b = _doc(s, 2, data=INV, uid="b")
        s.commit()
    assert _dup(test_db, b, "invoice", INV).passed is False
    assert _dup(test_db, a, "invoice", INV).passed is True


def test_different_type_does_not_match(test_db):
    rec = {"merchant_name": "Acme Corp", "document_number": "INV-1", "total_amount": "100"}
    with test_db.session_factory() as s:
        _doc(s, 1, dtype="receipt", data=rec, minutes=0)
        b = _doc(s, 2, dtype="invoice", data=INV, minutes=1)
        s.commit()
    assert _dup(test_db, b, "invoice", INV).passed is True


def test_receipt_uses_document_number(test_db):
    rec = {"merchant_name": "Shop", "document_number": "R1", "total_amount": "5.00"}
    with test_db.session_factory() as s:
        _doc(s, 1, dtype="receipt", data=rec, minutes=0)
        b = _doc(s, 2, dtype="receipt", data=rec, minutes=1)
        s.commit()
    assert _dup(test_db, b, "receipt", rec).passed is False
    assert _dup(test_db, b, "receipt", {**rec, "document_number": "R2"}).passed is True


def test_normalization_equalities(test_db):
    other = {"vendor_name": "  ACME   corp ", "invoice_number": " inv-1", "total_amount": "100"}
    with test_db.session_factory() as s:
        _doc(s, 1, data=other, minutes=0)
        b = _doc(s, 2, data=INV, minutes=1)
        s.commit()
    assert _dup(test_db, b, "invoice", INV).passed is False
    assert _dup(test_db, b, "invoice", {**INV, "total_amount": 100.004}).passed is False
    assert _dup(test_db, b, "invoice", {**INV, "total_amount": "100.01"}).passed is True


def test_contract_party_order_and_date_formats(test_db):
    c = {"parties": ["Beta Ltd", "alpha  inc"], "effective_date": "2024-03-01"}
    with test_db.session_factory() as s:
        _doc(s, 1, dtype="contract", data=c, minutes=0)
        b = _doc(s, 2, dtype="contract", data=c, minutes=1)
        s.commit()
    same = {"parties": ["ALPHA INC", " beta ltd"], "effective_date": "01/03/2024"}
    assert _dup(test_db, b, "contract", same).passed is False
    assert _dup(test_db, b, "contract", {**same, "effective_date": "2024-03-02"}).passed is True


def test_effective_json_prefers_latest_non_null_review(test_db):
    with test_db.session_factory() as s:
        a = _doc(s, 1, data=INV, minutes=0)
        review_records_repo.create(
            s, document_id=a.id, reviewer_status="corrected",
            corrected_json={**INV, "invoice_number": "INV-9"},
        )
        review_records_repo.create(s, document_id=a.id, reviewer_status="approved", corrected_json=None)
        b = _doc(s, 2, data=INV, minutes=1)
        s.commit()
    assert _dup(test_db, b, "invoice", INV).passed is True
    assert _dup(test_db, b, "invoice", {**INV, "invoice_number": "INV-9"}).passed is False


def test_unparseable_key_field_fails_naming_field(test_db):
    with test_db.session_factory() as s:
        b = _doc(s, 1, data=INV)
        s.commit()
    r = _dup(test_db, b, "invoice", {**INV, "total_amount": "abc"})
    assert r.passed is False and "total_amount" in r.details
    r = _dup(test_db, b, "invoice", {**INV, "vendor_name": " "})
    assert r.passed is False and "vendor_name" in r.details
