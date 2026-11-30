"""Property 42: lenient storage never loses model output (task 24.4)."""
import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.repositories import documents_repo, extraction_records_repo
from app.services.ai.extract import OllamaExtractor
from app.services.ai.prompts.registry import PromptRegistry
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeOllamaClient
from tests.fixtures.strategies import lenient_extraction_strategy

pytestmark = pytest.mark.property

_BAD = st.fixed_dictionaries(
    {},
    optional={
        "invoice_date": st.sampled_from(["2024-13-45", "not a date", ""]),
        "total_amount": st.sampled_from(["12,5 EUR", "N/A", "1e999x"]),
        "unknown_key": st.lists(st.integers(), max_size=3),
    },
)
_OBJECTS = lenient_extraction_strategy | _BAD
# Text that cannot contain a JSON object (no opening brace).
_NON_JSON = st.text(max_size=80).filter(lambda t: "{" not in t)
_TYPES = st.sampled_from(["invoice", "receipt", "contract"])


def _store(doc_type: str, raw: str):
    """Run the extractor on a scripted model reply and persist the outcome as the service does."""
    extractor = OllamaExtractor(FakeOllamaClient([raw]), PromptRegistry(8192))
    outcome = extractor.extract("Some document text", doc_type, 5.0)
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        with db.session_factory() as s:
            doc = documents_repo.create(
                s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h",
                mime_type="application/pdf", file_size=1,
            )
            extraction_records_repo.create(
                s, document_id=doc.id, document_type=doc_type, extraction_model="m",
                extraction_status=outcome.status, extracted_json=outcome.data,
                raw_output=outcome.raw_output, error_details=outcome.error_details,
            )
            s.commit()
            doc_id = doc.id
        with db.session_factory() as s:
            row = extraction_records_repo.latest(s, doc_id)
            result = (row.extracted_json, row.raw_output, row.extraction_status)
        files = list(Path(tmp).rglob("*"))
    return result, files


# Feature: documind-ai, Property 42: Lenient storage never loses model output
# **Validates: Requirements 6.5, 6.6, 6.7**
@settings(max_examples=100, deadline=None)
@given(obj=_OBJECTS, doc_type=_TYPES)
def test_parsable_object_stored_exactly(obj, doc_type):
    raw = json.dumps(obj)
    (stored_json, stored_raw, status), files = _store(doc_type, raw)
    assert stored_json == json.loads(raw)
    assert stored_raw == raw
    assert status in ("succeeded", "invalid")
    assert files == []


# Feature: documind-ai, Property 42: Lenient storage never loses model output
# **Validates: Requirements 6.5, 6.6, 6.7**
@settings(max_examples=100, deadline=None)
@given(raw=_NON_JSON, doc_type=_TYPES)
def test_unparsable_output_kept_raw_with_null_json(raw, doc_type):
    (stored_json, stored_raw, status), files = _store(doc_type, raw)
    assert stored_json is None
    assert stored_raw == raw
    assert status == "failed"
    assert files == []
