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
