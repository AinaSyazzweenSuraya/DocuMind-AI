"""Unit tests for OllamaExtractor (task 24.1)."""
from __future__ import annotations

import json

import pytest

from app.services.ai.extract import Extractor, OllamaExtractor
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from tests.fixtures.fakes import FakeOllamaClient

VALID = {"vendor_name": "Acme", "invoice_number": "A-1", "invoice_date": "2024-03-01", "total_amount": "10.50"}


def _make(responses, num_ctx=8192):
    client = FakeOllamaClient(responses)
    return OllamaExtractor(client, PromptRegistry(num_ctx)), client


def test_strictly_valid_succeeds():
    ex, client = _make([VALID])
    assert isinstance(ex, Extractor)
    out = ex.extract("Invoice text", "invoice", 120)
    assert out.status == "succeeded" and out.data == VALID
    assert out.raw_output == json.dumps(VALID) and out.error_details is None
    assert client.calls[0]["timeout_s"] == 120 and "Invoice text" in client.calls[0]["prompt"]


def test_invalid_date_preserved_not_coerced():
    bad = {**VALID, "invoice_date": "31/02/2024"}
    out = _make([bad])[0].extract("t", "invoice", 1)
    assert out.status == "invalid" and out.data == bad
    assert "invoice_date" in out.error_details


def test_non_json_is_failed_with_raw_kept_after_one_repair():
    ex, client = _make(["not json at all"])
    out = ex.extract("t", "invoice", 1)
    assert out.status == "failed" and out.data is None
    assert out.raw_output == "not json at all" and out.error_details
    assert len(client.calls) == 2


def test_repair_success():
    ex, client = _make(["oops", VALID])
    out = ex.extract("t", "invoice", 1)
    assert out.status == "succeeded" and out.data == VALID
    assert len(client.calls) == 2


def test_reasoning_block_and_fence_stripped():
    raw = "<think>I should {think} first</think>\n```json\n" + json.dumps(VALID) + "\n```"
    ex, client = _make([raw])
    out = ex.extract("t", "invoice", 1)
    assert out.status == "succeeded" and out.data == VALID and out.raw_output == raw
    assert len(client.calls) == 1


def test_truncation_recorded():
    ex, _ = _make([VALID], num_ctx=1100)
    out = ex.extract("x" * 5000, "invoice", 1)
    assert out.status == "succeeded" and "truncated" in out.error_details


def test_transport_failure_propagates():
    ex, _ = _make([LlmUnavailable("down")])
    with pytest.raises(LlmUnavailable):
        ex.extract("t", "invoice", 1)
