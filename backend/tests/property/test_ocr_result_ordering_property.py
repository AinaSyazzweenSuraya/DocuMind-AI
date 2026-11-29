"""Property 9: OCR results are returned in ascending page order with failure flags (task 17.4)."""
import pytest
from hypothesis import given, settings, strategies as st

from app.repositories import documents_repo, ocr_results_repo
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property


# Feature: documind-ai, Property 9: OCR results are returned and displayed in ascending page order with failure indicators
# **Validates: Requirements 4.7**
@settings(max_examples=100, deadline=None)
@given(
    pages=st.dictionaries(
        st.integers(min_value=1, max_value=500), st.booleans(), min_size=1, max_size=12
    ).flatmap(lambda d: st.permutations(list(d.items()))),
)
def test_ocr_results_ascending_with_failure_flags(pages):
    expected = dict(pages)
    db = new_test_db()
    with db.session_factory() as s:
        doc = documents_repo.create(
            s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h",
            mime_type="application/pdf", file_size=1,
        )
        other = documents_repo.create(
            s, original_filename="b.pdf", file_path="uploads/b.pdf", file_hash="h2",
            mime_type="application/pdf", file_size=1,
        )
        # insertion order is arbitrary (permutation); a page of another document must not leak in
        ocr_results_repo.upsert_page(s, document_id=other.id, page_number=1, ocr_engine="e", status="completed")
        for page, failed in pages:
            ocr_results_repo.upsert_page(
                s, document_id=doc.id, page_number=page, ocr_engine="e",
                status="failed" if failed else "completed",
                extracted_text="" if failed else f"text {page}",
                error_details=f"page {page} failed" if failed else None,
            )
        s.commit()
        for boxes in (False, True):
            rows = ocr_results_repo.list_by_document(s, doc.id, include_boxes=boxes)
            numbers = [r.page_number for r in rows]
            assert numbers == sorted(expected)
            for r in rows:
                assert (r.status == "failed") == expected[r.page_number]
                assert bool(r.error_details) == expected[r.page_number]
