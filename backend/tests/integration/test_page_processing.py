"""Per-page processing, image storage and failure recording (task 13.4; Req 3.3, 3.4, 3.5, 3.10)."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
from PIL import Image

from app.repositories import documents_repo, ocr_results_repo
from app.repositories.documents_repo import PathEscapeError
from app.services.preprocessing.page_store import PageImageStore
from app.services.preprocessing.processor import process_document
from app.services.preprocessing.steps import preprocess_page
from tests.fixtures.fakes import make_pdf_bytes


def _settings(tmp_path):
    return SimpleNamespace(DATA_DIR=tmp_path, OCR_MAX_SIDE_PX=2600, OCR_ENGINE="paddleocr")


def _setup(s, tmp_path, pages=3):
    up = tmp_path / "uploads"
    up.mkdir(parents=True)
    (up / "a.pdf").write_bytes(make_pdf_bytes(pages))
    doc = documents_repo.create(
        s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h", mime_type="application/pdf", file_size=1
    )
    return doc, up / "a.pdf"


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_both_variants_written_and_original_unchanged(test_db, tmp_path):
    with test_db.session_factory() as s:
        doc, orig = _setup(s, tmp_path, 3)
        before = _sha(orig)
        beats = []
        res = process_document(
            s, document_id=doc.id, source_rel_path=doc.file_path, is_pdf=True, page_count=3,
            settings=_settings(tmp_path), on_page=lambda d, t: beats.append((d, t)),
        )
        assert res.ok and res.succeeded_pages == [1, 2, 3] and not res.failed_pages
        assert beats == [(1, 3), (2, 3), (3, 3)]
        for n in (1, 2, 3):
            d = tmp_path / "processed" / doc.id
            assert (d / f"{n}_ocr.png").is_file() and (d / f"{n}_display.png").is_file()
        assert _sha(orig) == before
        assert sorted(p.name for p in tmp_path.iterdir()) == ["processed", "uploads"]
        assert [p.name for p in (tmp_path / "uploads").iterdir()] == ["a.pdf"]


def test_image_upload_is_one_page(test_db, tmp_path):
    with test_db.session_factory() as s:
        (tmp_path / "uploads").mkdir()
        Image.new("RGB", (200, 100), "white").save(tmp_path / "uploads" / "i.png")
        doc = documents_repo.create(
            s, original_filename="i.png", file_path="uploads/i.png", file_hash="h2", mime_type="image/png", file_size=1
        )
        res = process_document(
            s, document_id=doc.id, source_rel_path="uploads/i.png", is_pdf=False, page_count=1,
            settings=_settings(tmp_path),
        )
        assert res.succeeded_pages == [1]
        assert (tmp_path / "processed" / doc.id / "1_display.png").is_file()


def test_partial_failure_keeps_other_pages(test_db, tmp_path):
    def flaky(img, settings):
        flaky.n += 1
        if flaky.n == 2:
            raise ValueError("boom")
        return preprocess_page(img, settings)

    flaky.n = 0
    with test_db.session_factory() as s:
        doc, _ = _setup(s, tmp_path, 3)
        res = process_document(
            s, document_id=doc.id, source_rel_path=doc.file_path, is_pdf=True, page_count=3,
            settings=_settings(tmp_path), preprocess=flaky,
        )
        assert res.ok and res.failed_stage is None
        assert res.succeeded_pages == [1, 3] and list(res.failed_pages) == [2]
        d = tmp_path / "processed" / doc.id
        assert sorted(p.name for p in d.iterdir()) == ["1_display.png", "1_ocr.png", "3_display.png", "3_ocr.png"]
        rows = ocr_results_repo.list_by_document(s, doc.id)
        assert [(r.page_number, r.status) for r in rows] == [(2, "failed")]
        assert "boom" in rows[0].error_details and rows[0].extracted_text == ""


def test_total_failure_result(test_db, tmp_path):
    def bad(img, settings):
        raise RuntimeError("nope")

    with test_db.session_factory() as s:
        doc, _ = _setup(s, tmp_path, 2)
        res = process_document(
            s, document_id=doc.id, source_rel_path=doc.file_path, is_pdf=True, page_count=2,
            settings=_settings(tmp_path), preprocess=bad,
        )
        assert not res.ok and res.failed_stage == "preprocessing" and res.error == "no page could be processed"
        rows = ocr_results_repo.list_by_document(s, doc.id)
        assert [(r.page_number, r.status) for r in rows] == [(1, "failed"), (2, "failed")]


def test_original_outside_uploads_rejected(test_db, tmp_path):
    with test_db.session_factory() as s:
        doc, _ = _setup(s, tmp_path)
        with pytest.raises(PathEscapeError):
            process_document(
                s, document_id=doc.id, source_rel_path="../x.pdf", is_pdf=True, page_count=1, settings=_settings(tmp_path)
            )


def test_name_round_trip_and_path_escape(tmp_path):
    store = PageImageStore(tmp_path)
    for variant in ("ocr", "display"):
        p = store.resolve("doc-1", 12, variant)
        assert p == (tmp_path / "processed" / "doc-1" / f"12_{variant}.png").resolve()
        for ref in (store.parse(p), store.parse(store.relative_path("doc-1", 12, variant))):
            assert (ref.document_id, ref.page, ref.variant) == ("doc-1", 12, variant)
    for bad in [("..", 1, "ocr"), ("a/b", 1, "ocr"), ("a\\b", 1, "ocr"), ("d", 0, "ocr"), ("d", 1, "x"), ("", 1, "ocr")]:
        with pytest.raises(PathEscapeError):
            store.resolve(*bad)
    for bad in ["processed/d/0_ocr.png", "processed/../x/1_ocr.png", "uploads/a.pdf", "1_ocr.png"]:
        with pytest.raises(PathEscapeError):
            store.parse(bad)
