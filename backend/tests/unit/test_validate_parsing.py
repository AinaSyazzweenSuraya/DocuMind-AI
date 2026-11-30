from decimal import Decimal

import pytest

from app.services.ai.validate import parse_date, parse_money


@pytest.mark.parametrize("v,exp", [("2024-02-29", (2024, 2, 29)), ("31/12/2023", (2023, 12, 31)), (" 01/02/2024 ", (2024, 2, 1))])
def test_parse_date_valid(v, exp):
    d = parse_date(v)
    assert (d.year, d.month, d.day) == exp


@pytest.mark.parametrize("v", ["31/02/2024", "2023-02-29", "2024-13-01", "12/31/2024", "abc", "", None, 20240101, "1/2/2024"])
def test_parse_date_invalid(v):
    assert parse_date(v) is None


@pytest.mark.parametrize("v,exp", [("1,234.50", "1234.50"), ("  12 ", "12"), (5, "5"), (12.5, "12.5"), (Decimal("3.10"), "3.10"), ("-7.25", "-7.25")])
def test_parse_money_valid(v, exp):
    assert parse_money(v) == Decimal(exp)


def test_parse_money_keeps_precision_for_later_rounding():
    assert parse_money("10.005") == Decimal("10.005")
    assert parse_money("10.005").quantize(Decimal("0.01")) == Decimal("10.00")


@pytest.mark.parametrize("v", ["NaN", "nan", "Infinity", "-inf", float("nan"), float("inf"), "", "  ", "abc", "1.2.3", None, True, [1]])
def test_parse_money_invalid(v):
    assert parse_money(v) is None