"""Property 12: Strict extraction schemas round-trip through JSON (task 22.4)."""
import json

import pytest
from hypothesis import given, settings

from app.db.session import json_default
from tests.fixtures.strategies import contract_strategy, invoice_strategy, receipt_strategy

pytestmark = pytest.mark.property


def _roundtrip(instance):
    text = json.dumps(instance.model_dump(), default=json_default)
    return type(instance).model_validate(json.loads(text))


# Feature: documind-ai, Property 12: Strict extraction schemas round-trip through JSON
# **Validates: Requirements 20.6, 6.4**
@settings(max_examples=100, deadline=None)
@given(instance=invoice_strategy)
def test_invoice_roundtrip(instance):
    assert _roundtrip(instance) == instance


# Feature: documind-ai, Property 12: Strict extraction schemas round-trip through JSON
# **Validates: Requirements 20.6, 6.4**
@settings(max_examples=100, deadline=None)
@given(instance=receipt_strategy)
def test_receipt_roundtrip(instance):
    assert _roundtrip(instance) == instance


# Feature: documind-ai, Property 12: Strict extraction schemas round-trip through JSON
# **Validates: Requirements 20.6, 6.4**
@settings(max_examples=100, deadline=None)
@given(instance=contract_strategy)
def test_contract_roundtrip(instance):
    assert _roundtrip(instance) == instance
