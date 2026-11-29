"""OCR orchestration with FakeOcrEngine (task 14.3; Req 3.6, 4.1, 4.3-4.6)."""
from __future__ import annotations

from types import SimpleNamespace

from app.repositories import documents_repo, ocr_results_repo
from app.services.ai.ocr import OcrPageResult
from app.services.ai.ocr_stage import run_ocr
from app.services.preprocessing.processor import process_document
from tests.fixtures.fakes import FakeOcrEngine, make_pdf_bytes


def _settings(tmp_path, timeout=30):
    return SimpleNamespace(DATA_DIR=tmp_path, OCR_MAX_SIDE_PX=2600, OCR_ENGINE="paddleocr", OCR_PAGE_TIMEOUT_S=timeout)


def _prepare(s, tmp_path, pages):
    up = tmp_path / "uploads"
    up.mkdir(parents=True)
    (up / "a.pdf").write_bytes(make_pdf_bytes(pages))  # a PDF with a text layer
    doc = documents_repo.create(
        s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h", mime_type="application/pdf", file_size=1
    )
    pre = process_document(
        s, document_id=doc.id, source_rel_path=doc.file_path, is_pdf=True, page_count=pages, settings=_settings(tmp_path)
    )
    return doc, pre


def _rows(s, doc):
    return {r.page_number: r for r in ocr_results_repo.list_by_document(s, doc.id, include_boxes=True)}


def test_every_text_layer_page_is_sent_and_stored(test_db, tmp_path):
    boxes = [{"box": [[0, 0], [1, 0], [1, 1], [0, 1]], "text": "a", "confidence": 0.9}]
    eng = FakeOcrEngine({1: OcrPageResult(1, "succeeded", "p1", 0.9, bounding_boxes=boxes, processing_time_ms=7)})
    beats = []
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 3)
        res = run_ocr(s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng, settings=_settings(tmp_path),
                      on_page=lambda d, t: beats.append((d, t)))
        rows = _rows(s, doc)
    assert [c[1] for c in eng.calls] == [1, 2, 3]
    assert all(c[0].name.endswith("_ocr.png") for c in eng.calls)
    assert res.ok and res.succeeded_pages == [1, 2, 3] and res.failed_stage is None
    assert sorted(rows) == [1, 2, 3] and all(r.status == "completed" for r in rows.values())
    assert rows[1].bounding_boxes == boxes and rows[1].processing_time_ms == 7
    assert rows[2].bounding_boxes is None
    assert beats == [(1, 3), (2, 3), (3, 3)]


def test_mixed_outcomes_empty_text_and_timeout_continue(test_db, tmp_path):
    eng = FakeOcrEngine(
        {2: "", 3: FakeOcrEngine.failed(3, "bad image"), 4: "timeout"}, default_text="ok"
    )
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 4)
        res = run_ocr(s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng, settings=_settings(tmp_path))
        rows = _rows(s, doc)
    assert res.ok and res.succeeded_pages == [1, 2] and sorted(res.failed_pages) == [3, 4]
    assert rows[1].status == "completed" and rows[1].extracted_text == "ok"
    assert rows[2].status == "completed" and rows[2].extracted_text == ""
    assert rows[3].status == "failed" and "bad image" in rows[3].error_details
    assert rows[4].status == "failed" and "timed out" in rows[4].error_details
    assert len(rows) == 4


def test_slow_page_hits_timeout_runner(test_db, tmp_path):
    eng = FakeOcrEngine(delays={1: 1.5})
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 2)
        res = run_ocr(s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng,
                      settings=_settings(tmp_path, timeout=1), grace_s=0)
        rows = _rows(s, doc)
    assert res.succeeded_pages == [2] and rows[1].status == "failed" and "timed out after 1 s" in rows[1].error_details


def test_all_failed_reports_ocr_stage_and_keeps_other_rows(test_db, tmp_path):
    eng = FakeOcrEngine({1: FakeOcrEngine.failed(1, "boom"), 2: RuntimeError("engine down")})
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 3)
        # page 3 failed preprocessing earlier: its row must survive
        ocr_results_repo.upsert_page(s, document_id=doc.id, page_number=3, ocr_engine="paddleocr",
                                     status="failed", error_details="page 3: render")
        res = run_ocr(s, document_id=doc.id, pages=[1, 2], engine=eng, settings=_settings(tmp_path))
        rows = _rows(s, doc)
    assert not res.ok and res.failed_stage == "ocr" and "boom" in res.error
    assert sorted(rows) == [1, 2, 3] and all(r.status == "failed" for r in rows.values())
    assert rows[3].error_details == "page 3: render"
    assert "engine down" in rows[2].error_details
