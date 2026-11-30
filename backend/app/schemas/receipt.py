"""Receipt extraction schemas: Lenient (storage of LLM output) and Strict (design 6.3)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.schemas.invoice import LenientLineItem, LineItem

__all__ = ["ReceiptLenient", "ReceiptSchema"]


class ReceiptLenient(BaseModel):
    """Typed view of raw LLM output; unknown keys are preserved, nothing is coerced."""

    model_config = ConfigDict(extra="allow")

    merchant_name: str | None = None
    document_number: str | None = None
    transaction_date: str | None = None
    items: list[LenientLineItem] | None = None
    total_amount: str | float | int | None = None
    payment_method: str | None = None


class ReceiptSchema(BaseModel):
    """Strict_Schema: corrected or approved JSON only."""

    merchant_name: str
    document_number: str
    transaction_date: date
    items: list[LineItem] = []
    total_amount: Decimal
    payment_method: str | None = None
