"""Invoice extraction schemas: Lenient (storage of LLM output) and Strict (design 6.3)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

# Single shared encoder for Decimal/date/datetime; defined next to the JSON engine serializer.
from app.db.session import json_default

__all__ = [
    "InvoiceLenient",
    "InvoiceSchema",
    "LenientLineItem",
    "LineItem",
    "json_default",
]


class LenientLineItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    description: str | None = None
    quantity: str | float | int | None = None
    unit_price: str | float | int | None = None
    amount: str | float | int | None = None


class InvoiceLenient(BaseModel):
    """Typed view of raw LLM output; unknown keys are preserved, nothing is coerced."""

    model_config = ConfigDict(extra="allow")

    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    due_date: str | None = None
    line_items: list[LenientLineItem] | None = None
    subtotal: str | float | int | None = None
    tax_amount: str | float | int | None = None
    total_amount: str | float | int | None = None
    currency: str | None = None


class LineItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class InvoiceSchema(BaseModel):
    """Strict_Schema: corrected or approved JSON only."""

    vendor_name: str
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    line_items: list[LineItem] = []
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal
    currency: str | None = None
