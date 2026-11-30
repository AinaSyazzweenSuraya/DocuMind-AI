"""Property 14: each validation rule's pass/fail matches its specification (design 7.1)."""

from __future__ import annotations

import calendar
import re

import pytest
from hypothesis import given, settings, strategies as st

from app.services.ai.validate import RuleBasedValidator, build_duplicate_key
from tests.fixtures.fakes import FakeDuplicateLookup
from tests.fixtures.strategies import lenient_invoice_case

pytestmark = pytest.mark.property

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DMY = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _valid_date(v) -> bool:
    s = v.strip()
    m = _ISO.match(s)
    y, mo, d = (int(m[1]), int(m[2]), int(m[3])) if m else (0, 0, 0)
    if not m:
        m = _DMY.match(s)
        if not m:
            return False
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
    return 1 <= y and 1 <= mo <= 12 and 1 <= d <= calendar.monthrange(y, mo)[1]


def _fmt(c: int) -> str:
    sign = "-" if c < 0 else ""
    return f"{sign}{abs(c) // 100}.{abs(c) % 100:02d}"


@pytest.mark.parametrize("register_earlier", [False, True])
@settings(max_examples=100, deadline=None)
@given(case=lenient_invoice_case())
def test_each_rule_matches_its_specification(case, register_earlier) -> None:
    # Feature: documind-ai, Property 14: Each validation rule's pass/fail matches its specification on lenient data
    # **Validates: Requirements 7.3, 7.4, 7.5, 7.7, 7.8**
    data, plan = case
    dups = FakeDuplicateLookup()
    key_ok = (
        not _empty(data["vendor_name"])
        and not _empty(data["invoice_number"])
        and plan["total_cents"] is not None
    )
    if register_earlier and key_ok:
        dups.add_data("invoice", data)
    validator = RuleBasedValidator(dups)

    results = validator.validate("doc", "invoice", data)
    by = {r.rule_name: r for r in results}
    assert set(by) == {"required_fields", "date_validity", "numeric_validity", "duplicate", "total_consistency"}
    assert [r.rule_name for r in validator.validate("doc", "invoice", data)] == [r.rule_name for r in results]
    for r in results:
        assert r.passed or (r.details and len(r.details) <= 1000)

    # required_fields
    missing = [n for n in ("vendor_name", "invoice_number", "invoice_date", "total_amount") if _empty(data.get(n))]
    assert by["required_fields"].passed == (not missing)
    for n in missing:
        assert n in by["required_fields"].details

    # date_validity
    bad_dates = [n for n in ("invoice_date", "due_date") if not _empty(data[n]) and not _valid_date(data[n])]
    assert by["date_validity"].passed == (not bad_dates)
    for n in bad_dates:
        assert n in by["date_validity"].details

    # numeric_validity
    tm, tc = plan["total_mode"], plan["total_cents"]
    num_bad = tm in ("bad", "negative", "huge") or plan["tax_mode"] == "bad"
    assert by["numeric_validity"].passed == (not num_bad)
    if tm in ("bad", "negative", "huge"):
        assert "total_amount" in by["numeric_validity"].details
    if plan["tax_mode"] == "bad":
        assert "tax_amount" in by["numeric_validity"].details

    # duplicate
    dup_expected_fail = (not key_ok) or (register_earlier and key_ok)
    assert by["duplicate"].passed == (not dup_expected_fail)
    if not key_ok:
        failing = [n for n in ("vendor_name", "invoice_number", "total_amount") if (
            _empty(data.get(n)) or (n == "total_amount" and tc is None))]
        assert failing[0] in by["duplicate"].details

    # total_consistency
    tcr = by["total_consistency"]
    if tm == "missing":
        assert tcr.passed
    elif tm == "bad":
        assert not tcr.passed and "total_amount" in tcr.details
    elif plan["tax_mode"] == "bad":
        assert not tcr.passed and "tax_amount" in tcr.details
    elif not plan["amounts"]:
        assert tcr.passed
    else:
        diff = tc - plan["expected"]
        assert tcr.passed == (abs(diff) <= 1)
        if not tcr.passed:
            assert tcr.details == f"expected {_fmt(plan['expected'])}, found {_fmt(tc)}, difference {_fmt(diff)}"


@settings(max_examples=100, deadline=None)
@given(case=lenient_invoice_case())
def test_duplicate_key_is_normalisation_invariant(case) -> None:
    # Feature: documind-ai, Property 14: Each validation rule's pass/fail matches its specification on lenient data
    # **Validates: Requirements 7.4**
    data, plan = case
    if _empty(data["vendor_name"]) or _empty(data["invoice_number"]) or plan["total_cents"] is None:
        return
    noisy = dict(data, vendor_name="  " + data["vendor_name"].upper().replace(" ", "   ") + " ")
    assert build_duplicate_key("invoice", noisy) == build_duplicate_key("invoice", data)
