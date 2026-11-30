"""Unit tests for the prompt registry (task 22.1)."""

from __future__ import annotations

import re

import pytest
from pydantic import BaseModel

from app.schemas.contract import ContractSchema
from app.schemas.invoice import InvoiceSchema
from app.schemas.receipt import ReceiptSchema
from app.services.ai.prompts.registry import (
    CHARS_PER_TOKEN,
    ContextChunk,
    PromptRegistry,
    _item_model,
)

CTX = 2048
BUDGET = 1024


def _registry() -> PromptRegistry:
    return PromptRegistry(num_ctx=CTX, output_budget=BUDGET)


def test_classify_asks_for_type_and_confidence() -> None:
    out = _registry().classify("Invoice 42")
    assert "Invoice 42" in out.text
    assert '"document_type"' in out.text and '"confidence"' in out.text
    assert out.truncation is None


@pytest.mark.parametrize("kind", ["invoice", "receipt", "contract"])
def test_extract_renders_per_type(kind: str) -> None:
    out = _registry().extract(kind, "SOME TEXT")
    assert "SOME TEXT" in out.text
    assert f"this {kind}" in out.text
    assert "field_confidence" in out.text


def test_extract_unknown_type_rejected() -> None:
    with pytest.raises(ValueError):
        _registry().extract("other", "x")


def test_rag_numbering_is_one_based() -> None:
    chunks = [ContextChunk("a.pdf", 1, "alpha"), ContextChunk("b.pdf", 3, "beta")]
    text = _registry().rag_answer("What?", chunks)
    assert "[1] (doc: a.pdf, page 1) alpha" in text
    assert "[2] (doc: b.pdf, page 3) beta" in text
    assert "[0]" not in text
    assert "Question: What?" in text
    assert "The documents do not contain the answer." in text


def test_truncation_boundary() -> None:
    reg = _registry()
    overhead = len(reg.classify("").text)
    limit = (CTX - BUDGET) * CHARS_PER_TOKEN - overhead

    exact = reg.classify("x" * limit)
    assert exact.truncation is None
    assert len(exact.text) == (CTX - BUDGET) * CHARS_PER_TOKEN

    over = reg.classify("x" * (limit + 1))
    assert over.truncation is not None
    assert over.truncation.original_chars == limit + 1
    assert over.truncation.kept_chars == limit
    assert len(over.text) == (CTX - BUDGET) * CHARS_PER_TOKEN
    assert "truncated" in over.truncation.detail()


def test_budget_must_leave_room() -> None:
    with pytest.raises(ValueError):
        PromptRegistry(num_ctx=1024, output_budget=1024)


@pytest.mark.parametrize(
    "kind,schema",
    [("invoice", InvoiceSchema), ("receipt", ReceiptSchema), ("contract", ContractSchema)],
)
def test_extract_fields_match_strict_schema(kind: str, schema: type[BaseModel]) -> None:
    text = _registry().extract(kind, "x").text
    line = next(ln for ln in text.splitlines() if ln.startswith("Fields:"))
    top = re.sub(r"\{[^}]*\}", "", line)  # drop line-item subfield lists
    assert set(re.findall(r'"(\w+)"', top)) == set(schema.model_fields)
    for name, info in schema.model_fields.items():
        item = _item_model(info.annotation)
        if item is not None:
            sub = re.search(rf'"{name}" \(a list of \{{([^}}]*)\}}\)', line)
            assert sub is not None
            assert set(re.findall(r'"(\w+)"', sub.group(1))) == set(item.model_fields)
