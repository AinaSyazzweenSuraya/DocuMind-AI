"""Lookups from document type to its Strict and Lenient extraction models."""
from __future__ import annotations

from pydantic import BaseModel

from app.schemas.contract import ContractLenient, ContractSchema
from app.schemas.invoice import InvoiceLenient, InvoiceSchema
from app.schemas.receipt import ReceiptLenient, ReceiptSchema

__all__ = ["lenient_for", "schema_for"]

_STRICT: dict[str, type[BaseModel]] = {
    "invoice": InvoiceSchema,
    "receipt": ReceiptSchema,
    "contract": ContractSchema,
}
_LENIENT: dict[str, type[BaseModel]] = {
    "invoice": InvoiceLenient,
    "receipt": ReceiptLenient,
    "contract": ContractLenient,
}


def schema_for(document_type: str) -> type[BaseModel]:
    """Strict model for a document type; raises ValueError for an unknown type."""
    try:
        return _STRICT[document_type]
    except KeyError:
        raise ValueError(f"No extraction schema for document type {document_type!r}") from None


def lenient_for(document_type: str) -> type[BaseModel]:
    """Lenient model for a document type; raises ValueError for an unknown type."""
    try:
        return _LENIENT[document_type]
    except KeyError:
        raise ValueError(f"No lenient extraction schema for document type {document_type!r}") from None
