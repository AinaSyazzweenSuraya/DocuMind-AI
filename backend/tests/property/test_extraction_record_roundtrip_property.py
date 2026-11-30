"""Property 13: Extraction records round-trip through storage, lenient or strict (task 24.3)."""
import json

import pytest
from hypothesis import given, settings

from app.db.session import json_default
from app.repositories import documents_repo, extraction_records_repo
from tests.fixtures.db import new_test_db
from tests.fixtures.strategies import stored_extraction_strategy

pytestmark = pytest.mark.property


# Feature: documind-ai, Property 13: Extraction records round-trip through storage, lenient or strict
# **Validates: Requirements 20.7, 6.5, 6.6**
@settings(max_examples=100, deadline=None)
@given(stored=stored_extraction_strategy)
def test_extraction_record_round_trip(stored):
    extracted, raw, status = stored
    db = new_test_db()
    try:
        with db.session_factory() as s:
            doc = documents_repo.create(
                s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h",
                mime_type="application/pdf", file_size=1,
            )
            extraction_records_repo.create(
                s, document_id=doc.id, document_type="invoice", extraction_model="m",
                extraction_status=status, extracted_json=extracted, raw_output=raw,
            )
            s.commit()
            doc_id = doc.id
        with db.session_factory() as s:
            row = extraction_records_repo.latest(s, doc_id)
            # Decimal and date values survive the JSON encoder (Decimal as string, date as ISO).
            expected = None if extracted is None else json.loads(json.dumps(extracted, default=json_default))
            assert row.extracted_json == expected
            assert row.raw_output == raw
            assert row.extraction_status == status
    finally:
        db.engine.dispose()
