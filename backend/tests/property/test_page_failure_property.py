"""Property 7: partial page failures never abort a document; total failure does (task 13.6)."""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

from app.repositories import documents_repo, ocr_results_repo
from app.services.preprocessing.processor import process_document
from app.services.preprocessing.steps import preprocess_page
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import make_pdf_bytes

pytestmark = pytest.mark.property


@st.composite
def _pages_and_failures(draw):
    n = draw(st.integers(min_value=1, max_value=5))
    failed = draw(st.sets(st.integers(min_value=1, max_value=n)))
    return n, failed


# Feature: documind-ai, Property 7: Partial page failures never abort a document; total failure does
# **Validates: Requirements 3.4, 3.5**
@settings(max_examples=100, deadline=None)
@given(case=_pages_and_failures())
def test_partial_failures_never_abort_and_total_failure_does(case):
    n, failed = case
    ok_pages = [p for p in range(1, n + 1) if p not in failed]
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        (data_dir / "uploads").mkdir()
        (data_dir / "uploads" / "a.pdf").write_bytes(make_pdf_bytes(n))
        cfg = SimpleNamespace(DATA_DIR=data_dir, OCR_MAX_SIDE_PX=1200, OCR_ENGINE="paddleocr")
        calls = {"n": 0}

        def preprocess(img, settings_):
            calls["n"] += 1  # pages are processed in order, starting at page 1
            if calls["n"] in failed:
                raise ValueError(f"injected failure on page {calls['n']}")
            return preprocess_page(img, settings_)

        with db.session_factory() as s:
            doc = documents_repo.create(
                s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h",
                mime_type="application/pdf", file_size=1,
            )
            res = process_document(
                s, document_id=doc.id, source_rel_path=doc.file_path, is_pdf=True,
                page_count=n, settings=cfg, preprocess=preprocess,
            )
            rows = ocr_results_repo.list_by_document(s, doc.id)

        # every page was attempted; the run never aborts
        assert calls["n"] == n
        assert res.succeeded_pages == ok_pages
        assert sorted(res.failed_pages) == sorted(failed)
        # failed pages are recorded; successful pages have no failure row
        assert [(r.page_number, r.status) for r in rows] == [(p, "failed") for p in sorted(failed)]
        assert all(r.error_details and f"page {r.page_number}" in r.error_details for r in rows)
        out = data_dir / "processed" / doc.id
        for p in range(1, n + 1):
            for variant in ("ocr", "display"):
                assert (out / f"{p}_{variant}.png").is_file() == (p in ok_pages)
        if ok_pages:
            assert res.ok and res.failed_stage is None and res.error is None
        else:
            assert not res.ok
            assert res.failed_stage == "preprocessing"
            assert res.error == "no page could be processed"
