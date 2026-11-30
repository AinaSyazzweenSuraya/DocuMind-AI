"""Hypothesis strategies for extraction schemas (task 22.4)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from hypothesis import strategies as st

from app.schemas.contract import ContractSchema
from app.schemas.invoice import InvoiceSchema, LineItem
from app.schemas.receipt import ReceiptSchema

_TEXT = st.text(max_size=30)
_DATES = st.dates(min_value=date(1900, 1, 1), max_value=date(2100, 12, 31))
_DECIMALS = st.decimals(
    min_value=Decimal("-1000000000"),
    max_value=Decimal("1000000000"),
    allow_nan=False,
    allow_infinity=False,
    places=4,
)

line_item_strategy = st.builds(
    LineItem,
    description=_TEXT,
    quantity=st.none() | _DECIMALS,
    unit_price=st.none() | _DECIMALS,
    amount=st.none() | _DECIMALS,
)

invoice_strategy = st.builds(
    InvoiceSchema,
    vendor_name=_TEXT,
    invoice_number=_TEXT,
    invoice_date=_DATES,
    due_date=st.none() | _DATES,
    line_items=st.lists(line_item_strategy, max_size=4),
    subtotal=st.none() | _DECIMALS,
    tax_amount=st.none() | _DECIMALS,
    total_amount=_DECIMALS,
    currency=st.none() | _TEXT,
)

receipt_strategy = st.builds(
    ReceiptSchema,
    merchant_name=_TEXT,
    document_number=_TEXT,
    transaction_date=_DATES,
    items=st.lists(line_item_strategy, max_size=4),
    total_amount=_DECIMALS,
    payment_method=st.none() | _TEXT,
)

contract_strategy = st.builds(
    ContractSchema,
    parties=st.lists(_TEXT, max_size=4),
    effective_date=st.none() | _DATES,
    expiration_date=st.none() | _DATES,
    contract_value=st.none() | _DECIMALS,
    key_terms=st.lists(_TEXT, max_size=4),
    document_number=st.none() | _TEXT,
)

# Raw LLM-style JSON objects: any known or unknown keys, loosely typed values.
_JSON_SCALAR = st.none() | st.booleans() | st.integers(-(10**9), 10**9) | st.floats(
    allow_nan=False, allow_infinity=False, width=32
) | _TEXT
lenient_extraction_strategy = st.dictionaries(
    st.sampled_from(
        ["vendor_name", "invoice_number", "total_amount", "merchant_name", "parties", "extra_key", "notes"]
    ),
    _JSON_SCALAR | st.lists(_JSON_SCALAR, max_size=3),
    max_size=7,
)

# Task 24.3: everything the Extractor can store, as (extracted_json, raw_output, extraction_status).
_BAD_VALUES = st.sampled_from(["2024-13-45", "not a date", "12,5 EUR", "N/A", "", "1e999x"])
_lenient_with_bad_values = st.fixed_dictionaries(
    {},
    optional={
        "invoice_date": _BAD_VALUES,
        "total_amount": _BAD_VALUES | _DECIMALS,
        "due_date": _DATES,
        "extra_key": _JSON_SCALAR,
    },
)
_strict_dumps = (invoice_strategy | receipt_strategy | contract_strategy).map(lambda m: m.model_dump())

stored_extraction_strategy = st.one_of(
    st.tuples(_strict_dumps, st.none() | _TEXT, st.just("succeeded")),
    st.tuples(
        lenient_extraction_strategy | _lenient_with_bad_values,
        st.none() | _TEXT,
        st.sampled_from(["invalid", "succeeded"]),
    ),
    st.tuples(st.none(), st.text(max_size=60), st.sampled_from(["failed", "invalid"])),
)


# --------------------------------------------------------------------------
# Lenient invoice data for the validation-rule property test (task 30.5).
# Each draw is a (data, plan) pair; ``plan`` holds the facts the oracle needs.
# --------------------------------------------------------------------------
_DATE_CHOICES = st.sampled_from(
    [None, "", "   ", "2024-02-29", "31/12/2023", " 2023-01-05 ", "2023-02-30", "2023-13-01",
     "29/02/2023", "garbage", "2023/01/05", "5/1/2023"]
)
_TEXT_CHOICES = st.sampled_from([None, "", "  \t ", "Acme Ltd", "  ACME   ltd ", "Beta"])


def _cents(c: int) -> str:
    sign = "-" if c < 0 else ""
    c = abs(c)
    return f"{sign}{c // 100}.{c % 100:02d}"


@st.composite
def lenient_invoice_case(draw):
    n = draw(st.integers(min_value=0, max_value=4))
    amounts = [draw(st.integers(min_value=0, max_value=1_000_000)) for _ in range(n)]
    tax_mode = draw(st.sampled_from(["missing", "ok", "bad"]))
    tax = draw(st.integers(min_value=0, max_value=100_000))
    total_mode = draw(st.sampled_from(["ok", "ok", "missing", "bad", "negative", "huge"]))
    offset = draw(st.integers(min_value=-3, max_value=3))
    expected = sum(amounts) + (tax if tax_mode == "ok" else 0)
    data: dict = {
        "vendor_name": draw(_TEXT_CHOICES),
        "invoice_number": draw(_TEXT_CHOICES),
        "invoice_date": draw(_DATE_CHOICES),
        "due_date": draw(_DATE_CHOICES),
        "line_items": [{"description": "x", "amount": _cents(a)} for a in amounts],
    }
    total_cents: int | None
    if total_mode == "ok":
        total_cents = max(expected + offset, 0)
        data["total_amount"] = _cents(total_cents)
    elif total_mode == "negative":
        total_cents = -(abs(expected + offset) + 1)
        data["total_amount"] = _cents(total_cents)
    elif total_mode == "huge":
        total_cents = 100_000_000_000 + abs(offset)
        data["total_amount"] = _cents(total_cents)
    elif total_mode == "bad":
        total_cents = None
        data["total_amount"] = "abc"
    else:
        total_cents = None
        data["total_amount"] = draw(st.sampled_from([None, "", "  "]))
    if tax_mode == "ok":
        data["tax_amount"] = _cents(tax)
    elif tax_mode == "bad":
        data["tax_amount"] = "n/a"
    plan = {
        "amounts": amounts,
        "tax_mode": tax_mode,
        "tax": tax,
        "total_mode": total_mode,
        "total_cents": total_cents,
        "expected": expected,
    }
    return data, plan


# Task 31.4: (data, has_earlier_duplicate, status) for the validation idempotence property.
@st.composite
def validation_idempotence_case(draw):
    data, _plan = draw(lenient_invoice_case())
    return data, draw(st.booleans()), draw(st.sampled_from(["COMPLETED", "PROCESSING", "NEEDS_REVIEW"]))
