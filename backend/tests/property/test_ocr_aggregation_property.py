"""Property 8: OCR per-page outcomes aggregate correctly (task 14.4)."""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

from app.repositories import documents_repo, ocr_results_repo
from app.services.ai.ocr_stage import ALL_PAGES_FAILED, run_ocr
from app.services.preprocessing.page_store import PageImageStore
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeOcrEngine, FakeStageError, make_png_bytes

pytestmark = pytest.mark.property

_TEXT = st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=0x24F), max_size=30)
_OUTCOME = st.one_of(
    st.tuples(st.just("text"), _TEXT),  # includes the empty string: still completed
    st.tuples(st.just("failed"), st.just("engine said no")),
    st.tuples(st.just("raise"), st.just("boom")),
    st.tuples(st.just("timeout"), st.just("")),
)


# Feature: documind-ai, Property 8: OCR per-page outcomes aggregate correctly
# **Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6**
@settings(max_examples=100, deadline=None)
@given(outcomes=st.lists(_OUTCOME, min_size=1, max_size=5))
def test_ocr_outcomes_aggregate_correctly(outcomes):
    n = len(outcomes)
    script = {}
    for page, (kind, val) in enumerate(outcomes, start=1):
        if kind == "text":
            script[page] = val
        elif kind == "failed":
            script[page] = FakeOcrEngine.failed(page, val)
        elif kind == "raise":
            script[page] = FakeStageError(val)
        else:
            script[page] = "timeout"
    ok_pages = [p for p, (k, _) in enumerate(outcomes, start=1) if k == "text"]
    bad_pages = [p for p in range(1, n + 1) if p not in ok_pages]

    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        store = PageImageStore(data_dir)
        cfg = SimpleNamespace(DATA_DIR=data_dir, OCR_PAGE_TIMEOUT_S=5, OCR_ENGINE="paddleocr")
        engine = FakeOcrEngine(script)
        progress = []
        with db.session_factory() as s:
            doc = documents_repo.create(
                s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h",
                mime_type="application/pdf", file_size=1,
            )
            for p in range(1, n + 1):
                path = store.resolve(doc.id, p, "ocr")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(make_png_bytes())
            res = run_ocr(
                s, document_id=doc.id, pages=range(1, n + 1), engine=engine, settings=cfg,
                store=store, on_page=lambda d, t: progress.append((d, t)),
            )
            rows = ocr_results_repo.list_by_document(s, doc.id)

        # every page attempted exactly once, one row per page, no abort
        assert [c[1] for c in engine.calls] == list(range(1, n + 1))
        assert [r.page_number for r in rows] == list(range(1, n + 1))
        assert progress == [(i, n) for i in range(1, n + 1)]
        assert res.pages_total == n
        assert res.succeeded_pages == ok_pages
        assert sorted(res.failed_pages) == bad_pages
        for r, (kind, val) in zip(rows, outcomes):
            if kind == "text":
                assert r.status == "completed" and r.extracted_text == val
            else:
                assert r.status == "failed" and r.extracted_text == ""
                assert r.error_details and f"page {r.page_number}" in r.error_details
        # aggregate verdict
        if ok_pages:
            assert res.ok and res.failed_stage is None and res.error is None
        else:
            assert not res.ok and res.failed_stage == "ocr"
            assert res.error.startswith(ALL_PAGES_FAILED)
