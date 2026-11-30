"""Property 55: validation input selection (task 31.3)."""
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import func, select

from app.core.errors import ConflictError
from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from app.services.validation_service import select_validation_input
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

_BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)
# (minute offset, has_json); small range so timestamp ties occur. Order = insertion order.
_rows = st.lists(st.tuples(st.integers(0, 5), st.booleans()), max_size=7)


def _expected(rows):
    """Latest non-null by timestamp; ties broken by later insertion (rowid)."""
    best = None
    for i, (m, has) in enumerate(rows):
        if has and (best is None or (m, i) >= best[0]):
            best = ((m, i), i)
    return best[1] if best else None


# Feature: documind-ai, Property 55: Validation input is the latest non-null corrected JSON, else the latest extraction, else 409
# **Validates: Requirements 7.10, 7.11**
@settings(max_examples=100, deadline=None)
@given(extractions=_rows, reviews=_rows)
def test_validation_input_selection(extractions, reviews):
    db = new_test_db()
    with db.session_factory() as s:
        for d in ("d1", "other"):
            s.add(Document(id=d, original_filename=f"{d}.pdf", file_path=f"u/{d}.pdf", file_hash=f"h{d}",
                           mime_type="application/pdf", file_size=1))
        s.flush()
        for d in ("d1", "other"):  # "other" holds noise that must never be selected
            for i, (m, has) in enumerate(extractions):
                s.add(ExtractionRecord(id=f"x{d}{i}", document_id=d, document_type="invoice",
                                       extracted_json={"src": "x", "i": i} if has else None,
                                       extraction_model="m",
                                       extraction_status="succeeded" if i % 2 else "failed",
                                       created_at=_BASE + timedelta(minutes=m)))
                s.flush()
            for i, (m, has) in enumerate(reviews):
                s.add(ReviewRecord(id=f"r{d}{i}", document_id=d, reviewer_status="corrected",
                                   corrected_json={"src": "r", "i": i} if has else None,
                                   reviewed_at=_BASE + timedelta(minutes=m)))
                s.flush()
        s.commit()

    def counts(s):
        return tuple(s.scalar(select(func.count()).select_from(t)) for t in (ExtractionRecord, ReviewRecord, ValidationResult))

    with db.session_factory() as s:
        before = counts(s)
        r_idx = _expected(reviews)
        x_idx = _expected(extractions)
        if r_idx is not None:
            assert select_validation_input(s, "d1") == {"src": "r", "i": r_idx}
        elif x_idx is not None:
            assert select_validation_input(s, "d1") == {"src": "x", "i": x_idx}
        else:
            with pytest.raises(ConflictError) as ei:
                select_validation_input(s, "d1")
            assert "no extraction available" in str(ei.value)
        assert counts(s) == before
        assert s.scalar(select(func.count()).select_from(ValidationResult)) == 0
