"""Unit tests for the invoice Lenient and Strict schemas (Req 6.4, 6.5; design 6.3)."""
import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.invoice import InvoiceLenient, InvoiceSchema, json_default


def test_lenient_accepts_invalid_dates_numeric_strings_and_unknown_keys():
    raw = {
        "vendor_name": "Acme",
        "invoice_date": "31/02/2024",
        "total_amount": "1,234.50",
        "subtotal": 10,
        "line_items": [{"description": "x", "quantity": "two", "sku": "A1"}],
        "po_number": "PO-9",
    }
    m = InvoiceLenient.model_validate(raw)
    assert m.invoice_date == "31/02/2024"
    assert m.total_amount == "1,234.50"
    assert m.model_extra == {"po_number": "PO-9"}
    assert m.line_items[0].quantity == "two"
    assert m.line_items[0].model_extra == {"sku": "A1"}


def test_lenient_all_fields_optional():
    assert InvoiceLenient.model_validate({}).vendor_name is None


def test_strict_rejects_bad_values_naming_fields():
    with pytest.raises(ValidationError) as ei:
        InvoiceSchema.model_validate(
            {"vendor_name": "A", "invoice_number": "1", "invoice_date": "31/02/2024",
             "total_amount": "abc"}
        )
    locs = {e["loc"][0] for e in ei.value.errors()}
    assert {"invoice_date", "total_amount"} <= locs


def test_strict_requires_mandatory_fields():
    with pytest.raises(ValidationError) as ei:
        InvoiceSchema.model_validate({})
    locs = {e["loc"][0] for e in ei.value.errors()}
    assert locs == {"vendor_name", "invoice_number", "invoice_date", "total_amount"}


def test_strict_dump_json_mode_and_json_default():
    inv = InvoiceSchema.model_validate(
        {"vendor_name": "A", "invoice_number": "1", "invoice_date": "2024-02-29",
         "total_amount": "10.50", "line_items": [{"description": "d", "amount": "10.50"}]}
    )
    dumped = inv.model_dump(mode="json")
    assert dumped["invoice_date"] == "2024-02-29"
    assert dumped["total_amount"] == "10.50"
    assert InvoiceSchema.model_validate(dumped) == inv
    assert json.loads(json.dumps({"d": date(2024, 2, 29), "n": Decimal("1.5")}, default=json_default)) == {
        "d": "2024-02-29",
        "n": "1.5",
    }
