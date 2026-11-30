"""Unit tests for RuleBasedValidator: required_fields and date_validity (task 30.2)."""
from __future__ import annotations

from app.services.ai.validate import RuleBasedValidator, ValidationRuleResult
from tests.fixtures.fakes import FakeDuplicateLookup


def _v() -> RuleBasedValidator:
    return RuleBasedValidator(FakeDuplicateLookup())


def _by_name(res):
    return {r.rule_name: r for r in res}


INVOICE = {"vendor_name": "Acme", "invoice_number": "1", "invoice_date": "2024-02-29", "total_amount": "10.00"}


def test_valid_invoice_passes():
    r = _by_name(_v().validate("d", "invoice", INVOICE))
    assert r["required_fields"].passed and r["date_validity"].passed


def test_missing_empty_and_trimmed_empty_fields_fail_naming_fields():
    data = {**INVOICE, "vendor_name": "   ", "invoice_number": ""}
    del data["total_amount"]
    r = _by_name(_v().validate("d", "invoice", data))["required_fields"]
    assert not r.passed
    for n in ("vendor_name", "invoice_number", "total_amount"):
        assert n in r.details
    assert "invoice_date" not in r.details


def test_null_and_empty_list_fail_contract_parties():
    r = _by_name(_v().validate("d", "contract", {"parties": []}))["required_fields"]
    assert not r.passed and "parties" in r.details


def test_optional_fields_not_required():
    r = _by_name(_v().validate("d", "contract", {"parties": ["A"]}))
    assert r["required_fields"].passed and r["date_validity"].passed


def test_bad_dates_fail_and_dmy_passes():
    r = _by_name(_v().validate("d", "invoice", {**INVOICE, "invoice_date": "31/02/2024", "due_date": "15/03/2024"}))
    assert not r["date_validity"].passed
    assert "invoice_date" in r["date_validity"].details and "due_date" not in r["date_validity"].details
    r = _by_name(_v().validate("d", "receipt", {"transaction_date": 20240101}))
    assert not r["date_validity"].passed and "transaction_date" in r["date_validity"].details


def test_raising_rule_does_not_stop_others():
    v = _v()

    def boom(self, document_id, document_type, data):
        raise RuntimeError("x" * 2000)

    v.RULES = {"invoice": [boom, *RuleBasedValidator.RULES["invoice"]]}
    res = v.validate("d", "invoice", INVOICE)
    assert [r.rule_name for r in res] == ["boom", "required_fields", "date_validity", "numeric_validity", "duplicate", "total_consistency"]
    assert not res[0].passed and len(res[0].details) <= 1000
    assert res[1].passed and res[2].passed


def test_results_are_validation_rule_results():
    assert all(isinstance(r, ValidationRuleResult) for r in _v().validate("d", "receipt", {}))

def _inv(**kw):
    return {**INVOICE, "line_items": [{"description": "a", "amount": "6.00"}, {"description": "b", "amount": "3.00"}],
            "tax_amount": "1.00", **kw}


def test_numeric_validity_range_and_unparseable_name_fields():
    v = _v()
    assert _by_name(v.validate("d", "invoice", _inv()))["numeric_validity"].passed
    for val in ("0.00", "999,999,999.99"):
        assert _by_name(v.validate("d", "invoice", _inv(subtotal=val)))["numeric_validity"].passed
    for val in ("-0.01", "1000000000.00"):
        r = _by_name(v.validate("d", "invoice", _inv(subtotal=val)))["numeric_validity"]
        assert not r.passed and "subtotal" in r.details
    r = _by_name(v.validate("d", "invoice", _inv(tax_amount="abc", line_items=[{"amount": "NaN"}])))["numeric_validity"]
    assert not r.passed and "tax_amount" in r.details and "line_items[0].amount" in r.details
    assert not _by_name(v.validate("d", "contract", {"contract_value": "-1"}))["numeric_validity"].passed


def test_total_consistency_tolerance_and_mismatch_format():
    v = _v()
    assert _by_name(v.validate("d", "invoice", _inv()))["total_consistency"].passed
    assert _by_name(v.validate("d", "invoice", _inv(total_amount="10.01")))["total_consistency"].passed
    assert _by_name(v.validate("d", "invoice", _inv(total_amount="9.99")))["total_consistency"].passed
    r = _by_name(v.validate("d", "invoice", _inv(total_amount="10.02")))["total_consistency"]
    assert not r.passed
    assert r.details == "expected 10.00, found 10.02, difference 0.02"
    r = _by_name(v.validate("d", "invoice", _inv(total_amount="8")))["total_consistency"]
    assert r.details == "expected 10.00, found 8.00, difference -2.00"
    r = _by_name(v.validate("d", "invoice", _inv(total_amount="x")))["total_consistency"]
    assert not r.passed and "total_amount" in r.details
    r = _by_name(v.validate("d", "invoice", _inv(tax_amount="x")))["total_consistency"]
    assert not r.passed and "tax_amount" in r.details