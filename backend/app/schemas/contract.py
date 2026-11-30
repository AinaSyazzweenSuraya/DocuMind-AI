"""Contract extraction schemas: Lenient (storage of LLM output) and Strict (design 6.3)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

__all__ = ["ContractLenient", "ContractSchema"]


class ContractLenient(BaseModel):
    """Typed view of raw LLM output; unknown keys are preserved, nothing is coerced."""

    model_config = ConfigDict(extra="allow")

    parties: list[str] | None = None
    effective_date: str | None = None
    expiration_date: str | None = None
    contract_value: str | float | int | None = None
    key_terms: list[str] | None = None
    document_number: str | None = None


class ContractSchema(BaseModel):
    """Strict_Schema: corrected or approved JSON only."""

    parties: list[str]
    effective_date: date | None = None
    expiration_date: date | None = None
    contract_value: Decimal | None = None
    key_terms: list[str] = []
    document_number: str | None = None
