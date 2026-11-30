"""review_records / document_chunks models, migration 0006 and repositories (task 5.7)."""
from datetime import datetime, timedelta, timezone
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.db.session import Base
from app.repositories import document_chunks_repo, documents_repo, review_records_repo
TABLES = {"review_records", "document_chunks"}
T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )
def _rev(s, doc_id, **kw):
    kw.setdefault("reviewer_status", "approved")
    return review_records_repo.create(s, document_id=doc_id, **kw)
def _chunk(i, **over):
    c = {"page_number": 1, "chunk_text": f"text {i}", "chunk_index": i}
    c.update(over)
    return c
def _insert(s, table, row):
    cols, vals = ", ".join(row), ", ".join(f":{k}" for k in row)
    s.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({vals})"), row)
def _raw_rev(doc_id, **over):
    row = dict(id="r1", document_id=doc_id, reviewer_status="approved", reviewed_at="2025-01-01T00:00:00+00:00")
    row.update(over)
    return row
def _raw_chunk(doc_id, **over):
    row = dict(document_id=doc_id, page_number=1, chunk_text="t", chunk_index=0, created_at="2025-01-01T00:00:00+00:00")
    row.update(over)
    return row
def test_migration_matches_model(test_db):
    def inc(o, n, t, r, cmp):  # noqa: ANN001
        if t == "table":
            return n in TABLES
        return getattr(getattr(o, "table", None), "name", None) in TABLES
    with test_db.engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"include_object": inc}), Base.metadata)
    assert diff == []
def test_chunk_id_is_autoincrement(test_db):
    with test_db.engine.connect() as c:
        sql = c.execute(text("SELECT sql FROM sqlite_master WHERE name = 'document_chunks'")).scalar()
    assert "AUTOINCREMENT" in sql.upper()
@pytest.mark.parametrize(
    "over",
    [
        {"reviewer_status": "bogus"},
        {"reviewer_status": None},
        {"document_type_override": "memo"},
        {"reviewed_at": None},
    ],
)
def test_review_constraints(test_db, over):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        with pytest.raises(IntegrityError):
            _insert(s, "review_records", _raw_rev(d.id, **over))
@pytest.mark.parametrize("status,override", [("approved", None), ("corrected", "invoice"), ("corrected", "receipt"),
                                              ("corrected", "contract")])
def test_review_accepted_values(test_db, status, override):
    with test_db.session_factory() as s:
        d = _doc(s)
        _rev(s, d.id, reviewer_status=status, document_type_override=override)
@pytest.mark.parametrize(
    "over",
    [
        {"page_number": 0},
        {"page_number": None},
        {"chunk_text": ""},
        {"chunk_text": None},
        {"chunk_index": -1},
        {"chunk_index": None},
    ],
)
def test_chunk_constraints(test_db, over):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        with pytest.raises(IntegrityError):
            _insert(s, "document_chunks", _raw_chunk(d.id, **over))
def test_chunk_boundaries_accepted(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        rows = document_chunks_repo.bulk_insert(
            s, d.id, [_chunk(0, chunk_text="x"), _chunk(1, chunk_text="y" * 5000, page_number=7)]
        )
        s.commit()
        assert [r.chunk_index for r in rows] == [0, 1]
def test_unique_chunk_index_per_document(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        document_chunks_repo.bulk_insert(s, d.id, [_chunk(0)])
        document_chunks_repo.bulk_insert(s, other.id, [_chunk(0)])  # same index, other document
        s.commit()
        with pytest.raises(IntegrityError):
            document_chunks_repo.bulk_insert(s, d.id, [_chunk(0, chunk_text="dup")])
def test_fk_rejects_unknown_document(test_db):
    with test_db.session_factory() as s:
        with pytest.raises(IntegrityError):
            _rev(s, "missing")
    with test_db.session_factory() as s:
        with pytest.raises(IntegrityError):
            document_chunks_repo.bulk_insert(s, "missing", [_chunk(0)])
def test_review_json_round_trip_and_nulls(test_db):
    acks = [{"rule": "total_matches", "reason": "rounding"}]
    with test_db.session_factory() as s:
        d = _doc(s)
        _rev(s, d.id, reviewer_status="corrected", corrected_json={"total": "1.50"}, acknowledgements=acks,
             document_type_override="invoice", reviewer_id="alice")
        s.commit()
    with test_db.session_factory() as s:
        r = review_records_repo.latest(s, d.id)
        assert (r.corrected_json, r.acknowledgements, r.document_type_override, r.reviewer_id) == (
            {"total": "1.50"}, acks, "invoice", "alice")
    with test_db.session_factory() as s:
        d2 = _doc(s, 2)
        _rev(s, d2.id)
        s.commit()
        row = s.execute(
            text("SELECT corrected_json, acknowledgements, reviewer_id FROM review_records WHERE document_id = :d"),
            {"d": d2.id},
        ).one()
        assert tuple(row) == (None, None, None)  # SQL NULL, not JSON 'null'
def test_latest_review_prefers_newest_reviewed_at(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        assert review_records_repo.latest(s, d.id) is None
        new = _rev(s, d.id, reviewed_at=T0 + timedelta(seconds=5))
        _rev(s, d.id, reviewed_at=T0)  # inserted later, but older
        _rev(s, other.id, reviewed_at=T0 + timedelta(days=1))
        s.commit()
        assert review_records_repo.latest(s, d.id).id == new.id
def test_latest_review_tie_breaks_by_rowid(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        ids = [_rev(s, d.id, reviewed_at=T0, reviewer_id=str(i)).id for i in range(3)]
        s.commit()
        assert review_records_repo.latest(s, d.id).id == ids[-1]
def test_chunks_list_ordered_by_chunk_index_with_ascending_ids(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        rows = document_chunks_repo.bulk_insert(s, d.id, [_chunk(2), _chunk(0), _chunk(1, page_number=2)])
        document_chunks_repo.bulk_insert(s, other.id, [_chunk(0)])
        s.commit()
        ids = [r.id for r in rows]
        assert all(isinstance(i, int) for i in ids) and ids == sorted(ids) and len(set(ids)) == 3
        got = document_chunks_repo.list_by_document(s, d.id)
        assert [(c.chunk_index, c.page_number) for c in got] == [(0, 1), (1, 2), (2, 1)]
        assert document_chunks_repo.list_by_document(s, "none") == []
        assert document_chunks_repo.bulk_insert(s, d.id, []) == []
def test_chunk_ids_not_reused_after_delete(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        first = document_chunks_repo.bulk_insert(s, d.id, [_chunk(0), _chunk(1)])
        s.commit()
        max_id = max(r.id for r in first)
        document_chunks_repo.delete_by_document(s, d.id)
        s.commit()
        again = document_chunks_repo.bulk_insert(s, d.id, [_chunk(0)])
        assert again[0].id > max_id
def test_bulk_insert_failure_inserts_nothing(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        with pytest.raises(IntegrityError):
            document_chunks_repo.bulk_insert(s, d.id, [_chunk(0), _chunk(1, chunk_text="")])
        s.rollback()
        assert document_chunks_repo.list_by_document(s, d.id) == []
def test_chunks_delete_by_document(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        document_chunks_repo.bulk_insert(s, d.id, [_chunk(0), _chunk(1)])
        document_chunks_repo.bulk_insert(s, other.id, [_chunk(0)])
        s.commit()
        assert document_chunks_repo.delete_by_document(s, d.id) == 2
        assert document_chunks_repo.delete_by_document(s, d.id) == 0
        s.commit()
        assert document_chunks_repo.list_by_document(s, d.id) == []
        assert len(document_chunks_repo.list_by_document(s, other.id)) == 1
def test_cascade_on_document_delete(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _rev(s, d.id)
        document_chunks_repo.bulk_insert(s, d.id, [_chunk(0)])
        s.commit()
        s.execute(text("DELETE FROM documents WHERE id = :i"), {"i": d.id})
        s.commit()
        for t in TABLES:
            assert s.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0
def test_chunks_delete_by_ids(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        rows = document_chunks_repo.bulk_insert(s, d.id, [_chunk(0), _chunk(1), _chunk(2)])
        s.commit()
        assert document_chunks_repo.delete_by_ids(s, []) == 0
        assert document_chunks_repo.delete_by_ids(s, [rows[0].id, rows[2].id, 99999]) == 2
        s.commit()
        assert [c.chunk_index for c in document_chunks_repo.list_by_document(s, d.id)] == [1]
def test_replace_chunks_swaps_rows(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        document_chunks_repo.bulk_insert(s, d.id, [_chunk(0), _chunk(1)])
        document_chunks_repo.bulk_insert(s, other.id, [_chunk(0)])
        s.commit()
        document_chunks_repo.replace_chunks(s, d.id, [_chunk(0, chunk_text="new0"), _chunk(1, chunk_text="new1"),
                                                      _chunk(2, chunk_text="new2")])
        s.commit()
        assert [c.chunk_text for c in document_chunks_repo.list_by_document(s, d.id)] == ["new0", "new1", "new2"]
        assert len(document_chunks_repo.list_by_document(s, other.id)) == 1
def test_replace_chunks_failure_keeps_previous_rows(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        document_chunks_repo.bulk_insert(s, d.id, [_chunk(0), _chunk(1)])
        s.commit()
        with pytest.raises(IntegrityError):
            document_chunks_repo.replace_chunks(s, d.id, [_chunk(0, chunk_text="new"), _chunk(1, chunk_text="")])
        # savepoint rolled back: previous rows intact even before the caller rolls back
        assert [c.chunk_text for c in document_chunks_repo.list_by_document(s, d.id)] == ["text 0", "text 1"]
        s.rollback()
        assert [c.chunk_text for c in document_chunks_repo.list_by_document(s, d.id)] == ["text 0", "text 1"]
