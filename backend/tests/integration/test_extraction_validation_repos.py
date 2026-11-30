"""extraction_records / validation_results models, migration 0005 and repositories (task 5.6)."""
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import Base
from app.repositories import documents_repo, extraction_records_repo, validation_results_repo

TABLES = {"extraction_records", "validation_results"}
T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )


def _ext(s, doc_id, **kw):
    kw.setdefault("document_type", "invoice")
    kw.setdefault("extraction_model", "m")
    kw.setdefault("extraction_status", "succeeded")
    return extraction_records_repo.create(s, document_id=doc_id, **kw)


def _vr(rule, result="pass", details="ok"):
    return {"validation_rule": rule, "result": result, "details": details}


def _insert(s, table, row):
    cols, vals = ", ".join(row), ", ".join(f":{k}" for k in row)
    s.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({vals})"), row)


def _raw_ext(doc_id, **over):
    row = dict(id="e1", document_id=doc_id, document_type="invoice", extraction_model="m",
               extraction_status="succeeded", created_at="2025-01-01T00:00:00+00:00")
    row.update(over)
    return row


def _raw_val(doc_id, **over):
    row = dict(id="v1", document_id=doc_id, validation_rule="r", result="pass", details="d",
               created_at="2025-01-01T00:00:00+00:00")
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


@pytest.mark.parametrize("over", [{"extraction_status": "bogus"}, {"extraction_status": None}, {"extraction_model": None}])
def test_extraction_constraints(test_db, over):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        with pytest.raises(IntegrityError):
            _insert(s, "extraction_records", _raw_ext(d.id, **over))


@pytest.mark.parametrize("status", ["succeeded", "invalid", "failed"])
def test_extraction_status_values_accepted(test_db, status):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d.id, extraction_status=status)


@pytest.mark.parametrize("over", [{"result": "bogus"}, {"result": None}, {"details": None}, {"details": "x" * 1001}])
def test_validation_constraints(test_db, over):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        with pytest.raises(IntegrityError):
            _insert(s, "validation_results", _raw_val(d.id, **over))


def test_details_length_boundary(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        validation_results_repo.replace_for_document(s, d.id, [_vr("a", details="x" * 1000)])
        s.commit()
        with pytest.raises(IntegrityError):
            validation_results_repo.replace_for_document(s, d.id, [_vr("a", details="x" * 1001)])


def test_fk_rejects_unknown_document(test_db):
    with test_db.session_factory() as s:
        with pytest.raises(IntegrityError):
            _ext(s, "missing")
    with test_db.session_factory() as s:
        with pytest.raises(IntegrityError):
            validation_results_repo.replace_for_document(s, "missing", [_vr("a")])


def test_null_json_keeps_raw_output(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d.id, extraction_status="failed", extracted_json=None, raw_output="not json {", error_details="bad")
        s.commit()
    with test_db.session_factory() as s:
        r = extraction_records_repo.latest(s, d.id)
        assert (r.extracted_json, r.raw_output, r.error_details, r.field_confidence) == (None, "not json {", "bad", None)
        row = s.execute(text("SELECT extracted_json, field_confidence FROM extraction_records")).one()
        assert tuple(row) == (None, None)  # SQL NULL, not JSON 'null'


def test_json_round_trip_with_decimal_and_date(test_db):
    data = {"total": Decimal("12.50"), "date": date(2025, 3, 4), "when": datetime(2025, 3, 4, 5, 6, tzinfo=timezone.utc),
            "bad_date": "2025-13-45"}
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d.id, extracted_json=data, field_confidence={"total": 0.9})
        s.commit()
    with test_db.session_factory() as s:
        r = extraction_records_repo.latest(s, d.id)
        assert r.extracted_json == {"total": "12.50", "date": "2025-03-04", "when": "2025-03-04T05:06:00+00:00",
                                    "bad_date": "2025-13-45"}
        assert r.field_confidence == {"total": 0.9}
        stored = s.execute(text("SELECT extracted_json FROM extraction_records")).scalar()
        assert json.loads(stored)["total"] == "12.50"


def test_latest_prefers_newest_created_at(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        assert extraction_records_repo.latest(s, d.id) is None
        new = _ext(s, d.id, created_at=T0 + timedelta(seconds=5))
        _ext(s, d.id, created_at=T0)  # inserted later, but older
        _ext(s, other.id, created_at=T0 + timedelta(days=1))
        s.commit()
        assert extraction_records_repo.latest(s, d.id).id == new.id


def test_latest_tie_breaks_by_rowid(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        ids = [_ext(s, d.id, created_at=T0, raw_output=str(i)).id for i in range(3)]
        s.commit()
        assert extraction_records_repo.latest(s, d.id).id == ids[-1]
        assert [r.id for r in extraction_records_repo.list_by_document(s, d.id)] == ids


def test_many_rows_per_document_and_list_order(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        b = _ext(s, d.id, created_at=T0 + timedelta(seconds=1))
        a = _ext(s, d.id, created_at=T0)
        s.commit()
        assert [r.id for r in extraction_records_repo.list_by_document(s, d.id)] == [a.id, b.id]
        assert extraction_records_repo.list_by_document(s, "none") == []


def test_extraction_delete_by_document(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        _ext(s, d.id)
        _ext(s, d.id)
        _ext(s, other.id)
        s.commit()
        assert extraction_records_repo.delete_by_document(s, d.id) == 2
        assert extraction_records_repo.delete_by_document(s, d.id) == 0
        s.commit()
        assert extraction_records_repo.latest(s, d.id) is None
        assert len(extraction_records_repo.list_by_document(s, other.id)) == 1


def test_replace_validation_results_replaces_only_that_document(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        validation_results_repo.replace_for_document(s, d.id, [_vr("a"), _vr("b", "fail", "bad")])
        validation_results_repo.replace_for_document(s, other.id, [_vr("z")])
        s.commit()
        validation_results_repo.replace_for_document(s, d.id, [_vr("c")])
        s.commit()
        assert [r.validation_rule for r in validation_results_repo.list_by_document(s, d.id)] == ["c"]
        assert [r.validation_rule for r in validation_results_repo.list_by_document(s, other.id)] == ["z"]
        validation_results_repo.replace_for_document(s, d.id, [])  # an empty run clears the rows
        s.commit()
        assert validation_results_repo.list_by_document(s, d.id) == []


def test_replace_is_atomic_on_failure(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        doc_id = d.id
        validation_results_repo.replace_for_document(s, d.id, [_vr("old1"), _vr("old2", "fail", "x")])
        s.commit()
        # The second row violates the result CHECK, after the old rows were deleted.
        with pytest.raises(IntegrityError):
            validation_results_repo.replace_for_document(s, d.id, [_vr("new1"), _vr("new2", result="bogus")])
        s.commit()
    with test_db.session_factory() as s:
        rows = validation_results_repo.list_by_document(s, doc_id)
        assert [(r.validation_rule, r.result) for r in rows] == [("old1", "pass"), ("old2", "fail")]


def test_replace_is_atomic_on_non_db_failure(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        validation_results_repo.replace_for_document(s, d.id, [_vr("old")])
        s.commit()
        with pytest.raises(KeyError):
            validation_results_repo.replace_for_document(s, d.id, [_vr("new"), {"validation_rule": "x"}])
        s.commit()
        assert [r.validation_rule for r in validation_results_repo.list_by_document(s, d.id)] == ["old"]


def test_cascade_on_document_delete(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d.id)
        validation_results_repo.replace_for_document(s, d.id, [_vr("a")])
        s.commit()
        s.execute(text("DELETE FROM documents WHERE id = :i"), {"i": d.id})
        s.commit()
        for t in TABLES:
            assert s.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0


def test_each_attempt_is_a_new_row_and_latest_is_the_last(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        first = _ext(s, d.id, extraction_status="invalid", raw_output="not json", created_at=T0)
        second = _ext(s, d.id, extracted_json={"n": 1}, created_at=T0 + timedelta(seconds=1))
        third = _ext(s, d.id, extracted_json={"n": 2}, created_at=T0 + timedelta(seconds=2))
        s.commit()
        assert len({first.id, second.id, third.id}) == 3
        assert extraction_records_repo.latest(s, d.id).id == third.id
        assert len(extraction_records_repo.list_by_document(s, d.id)) == 3


def test_output_columns_are_immutable_after_creation(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        doc_id = d.id
        r = _ext(s, doc_id, extracted_json={"n": 1}, raw_output="raw")
        s.commit()
        r.extracted_json = {"n": 2}
        with pytest.raises(ValueError, match="immutable"):
            s.flush()
        s.rollback()
        r = extraction_records_repo.latest(s, doc_id)
        r.raw_output = "changed"
        with pytest.raises(ValueError, match="immutable"):
            s.flush()
        s.rollback()
    with test_db.session_factory() as s:
        r = extraction_records_repo.latest(s, doc_id)
        assert (r.extracted_json, r.raw_output) == ({"n": 1}, "raw")
