"""ocr_results model, migration 0004 and repository (task 5.5)."""
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import instance_state

from app.db.session import Base
from app.repositories import documents_repo, ocr_results_repo

TABLES = {"ocr_results"}
BOXES = [{"box": [[0, 0], [1, 0], [1, 1], [0, 1]], "text": "hi", "confidence": 0.9}]


def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )


def _page(s, doc_id, n, **kw):
    kw.setdefault("ocr_engine", "paddleocr")
    kw.setdefault("status", "completed")
    return ocr_results_repo.upsert_page(s, document_id=doc_id, page_number=n, **kw)


def _raw(doc_id, **over):
    row = dict(id="r1", document_id=doc_id, page_number=1, ocr_engine="e", status="completed",
               created_at="2025-01-01T00:00:00+00:00")
    row.update(over)
    return row


def _insert(s, row):
    cols, vals = ", ".join(row), ", ".join(f":{k}" for k in row)
    s.execute(text(f"INSERT INTO ocr_results ({cols}) VALUES ({vals})"), row)


def test_migration_matches_model(test_db):
    def inc(o, n, t, r, cmp):  # noqa: ANN001
        if t == "table":
            return n in TABLES
        return getattr(getattr(o, "table", None), "name", None) in TABLES

    with test_db.engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"include_object": inc}), Base.metadata)
    assert diff == []


@pytest.mark.parametrize("over", [{"page_number": 0}, {"page_number": -1}, {"status": "bogus"}, {"status": None}])
def test_check_constraints(test_db, over):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        with pytest.raises(IntegrityError):
            _insert(s, _raw(d.id, **over))


def test_large_page_number_has_no_upper_bound(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        assert _page(s, d.id, 100000).page_number == 100000


def test_unique_document_page(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        _insert(s, _raw(d.id, id="a"))
        with pytest.raises(IntegrityError):
            _insert(s, _raw(d.id, id="b"))
        s.rollback()
        d2 = _doc(s, 2)  # same page number on another document is fine
        _insert(s, _raw(d2.id, id="c"))


def test_fk_rejects_unknown_document(test_db):
    with test_db.session_factory() as s:
        with pytest.raises(IntegrityError):
            _page(s, "missing", 1)


def test_list_is_ordered_by_page_and_scoped(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        for n in (3, 1, 2):
            _page(s, d.id, n, extracted_text=f"t{n}")
        _page(s, other.id, 1)
        s.commit()
        assert [r.page_number for r in ocr_results_repo.list_by_document(s, d.id)] == [1, 2, 3]
        assert ocr_results_repo.list_by_document(s, "none") == []


def test_empty_text_completed_row(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _page(s, d.id, 1)  # no text given
        s.commit()
    with test_db.session_factory() as s:
        (r,) = ocr_results_repo.list_by_document(s, d.id)
        assert r.extracted_text == "" and r.status == "completed" and r.error_details is None
        assert r.processing_time_ms is None
        assert s.execute(text("SELECT bounding_boxes FROM ocr_results")).scalar() is None  # SQL NULL


def test_extracted_text_server_default_is_empty(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        _insert(s, _raw(d.id))
        assert s.execute(text("SELECT extracted_text FROM ocr_results")).scalar() == ""


def test_failed_row_keeps_error_details(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _page(s, d.id, 1, status="failed", error_details="OCR timed out after 30 s", processing_time_ms=30000)
        s.commit()
    with test_db.session_factory() as s:
        (r,) = ocr_results_repo.list_by_document(s, d.id)
        assert (r.status, r.error_details, r.extracted_text, r.processing_time_ms) == (
            "failed", "OCR timed out after 30 s", "", 30000)


def test_upsert_replaces_existing_page(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        first = _page(s, d.id, 1, status="failed", error_details="boom", ocr_engine="a")
        s.commit()
        second = _page(s, d.id, 1, extracted_text="ok", bounding_boxes=BOXES, processing_time_ms=5, ocr_engine="b")
        s.commit()
        assert second.id == first.id
        assert s.execute(text("SELECT count(*) FROM ocr_results")).scalar() == 1
    with test_db.session_factory() as s:
        (r,) = ocr_results_repo.list_by_document(s, d.id, include_boxes=True)
        assert (r.status, r.error_details, r.extracted_text, r.ocr_engine, r.processing_time_ms) == (
            "completed", None, "ok", "b", 5)
        assert r.bounding_boxes == BOXES


def test_boxes_projection(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _page(s, d.id, 1, bounding_boxes=BOXES)
        s.commit()
    with test_db.session_factory() as s:
        (r,) = ocr_results_repo.list_by_document(s, d.id)
        assert "bounding_boxes" in instance_state(r).unloaded
        (r,) = ocr_results_repo.list_by_document(s, d.id, include_boxes=True)
        assert "bounding_boxes" not in instance_state(r).unloaded and r.bounding_boxes == BOXES


def test_delete_by_document(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        _page(s, d.id, 1)
        _page(s, d.id, 2)
        _page(s, other.id, 1)
        s.commit()
        assert ocr_results_repo.delete_by_document(s, d.id) == 2
        assert ocr_results_repo.delete_by_document(s, d.id) == 0
        s.commit()
        assert ocr_results_repo.list_by_document(s, d.id) == []
        assert len(ocr_results_repo.list_by_document(s, other.id)) == 1


def test_cascade_on_document_delete(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _page(s, d.id, 1)
        s.commit()
        s.execute(text("DELETE FROM documents WHERE id = :i"), {"i": d.id})
        s.commit()
        assert s.execute(text("SELECT count(*) FROM ocr_results")).scalar() == 0
