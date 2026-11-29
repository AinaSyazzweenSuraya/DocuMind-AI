"""documents model, migration 0002 and repository (task 5.3)."""
from datetime import datetime, timedelta, timezone

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import Base
from app.repositories import documents_repo as repo
from app.schemas.documents import DocumentRecord


def _mk(session, n=1, **kw):
    args = dict(
        original_filename=f"f{n}.pdf", file_path=f"uploads/{n}.pdf", file_hash=f"h{n}",
        mime_type="application/pdf", file_size=10,
    )
    args.update(kw)
    return repo.create(session, **args)


def _insert(db, **over):
    row = dict(
        id="x", original_filename="a", file_path="p", file_hash="hh", mime_type="m", file_size=1,
        uploaded_at="2025-01-01T00:00:00.000000+00:00", updated_at="2025-01-01T00:00:00.000000+00:00",
    )
    row.update(over)
    cols = ", ".join(row)
    vals = ", ".join(f":{k}" for k in row)
    with db.engine.begin() as c:
        c.execute(text(f"INSERT INTO documents ({cols}) VALUES ({vals})"), row)


def test_migration_matches_model(test_db):
    with test_db.engine.connect() as c:
        ctx = MigrationContext.configure(c, opts={"include_object": lambda o, n, t, r, cmp: (
            n == "documents" if t == "table" else getattr(getattr(o, "table", None), "name", "documents") == "documents"
        )})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_create_defaults_and_record(test_db):
    with test_db.session_factory() as s:
        d = _mk(s, page_count=2)
        s.commit()
        rec = DocumentRecord.model_validate(d)
    assert rec.status == "PENDING" and rec.index_status == "not_indexed" and rec.escalated is False
    assert rec.uploaded_at.tzinfo is not None and rec.page_count == 2


def test_unique_file_hash_and_get_by_hash(test_db):
    with test_db.session_factory() as s:
        d = _mk(s, 1)
        s.commit()
        assert repo.get_by_hash(s, "h1").id == d.id
        assert repo.get(s, d.id).id == d.id and repo.get_for_update(s, d.id).id == d.id
        assert repo.get_by_hash(s, "nope") is None
        with pytest.raises(IntegrityError):
            _mk(s, 2, file_hash="h1")


@pytest.mark.parametrize(
    "over",
    [
        {"file_size": 0},
        {"status": "BOGUS"},
        {"status": "pending"},
        {"document_type": "memo"},
        {"classification_confidence": 1.5},
        {"classification_confidence": -0.1},
        {"failed_stage": "upload"},
        {"review_reason": "other"},
        {"escalated": 2},
        {"index_status": "maybe"},
    ],
)
def test_check_constraints_reject(test_db, over):
    with pytest.raises(IntegrityError):
        _insert(test_db, **over)


def test_valid_values_accepted(test_db):
    _insert(test_db, document_type="invoice", classification_confidence=1.0, escalated=1, index_status="indexed")


def test_failed_consistency(test_db):
    ok = dict(status="FAILED", failed_stage="ocr", last_error="boom")
    _insert(test_db, **ok)
    for bad in (
        dict(status="FAILED", last_error="boom"),
        dict(status="FAILED", failed_stage="ocr"),
        dict(status="FAILED", failed_stage="ocr", last_error="e", review_reason="empty_text"),
    ):
        with pytest.raises(IntegrityError):
            _insert(test_db, id="y", file_hash="h2", **bad)


def test_needs_review_consistency(test_db):
    _insert(test_db, status="NEEDS_REVIEW", review_reason="low_confidence")
    for bad in (
        dict(status="NEEDS_REVIEW"),
        dict(status="NEEDS_REVIEW", review_reason="empty_text", failed_stage="ocr"),
        dict(status="NEEDS_REVIEW", review_reason="empty_text", last_error="e"),
    ):
        with pytest.raises(IntegrityError):
            _insert(test_db, id="y", file_hash="h2", **bad)


def test_approved_may_keep_review_reason(test_db):
    _insert(test_db, status="APPROVED", review_reason="low_confidence")


def test_list_ordering_newest_first(test_db):
    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with test_db.session_factory() as s:
        ids = []
        for n in range(3):
            d = _mk(s, n)
            d.uploaded_at = base + timedelta(hours=[1, 3, 2][n])
            ids.append(d.id)
        s.commit()
        assert [d.id for d in repo.list_by_uploaded_desc(s)] == [ids[1], ids[2], ids[0]]
        assert len(repo.list_by_uploaded_desc(s, limit=2)) == 2


def test_set_classification_and_index_status(test_db):
    with test_db.session_factory() as s:
        d = _mk(s)
        s.commit()
        before = d.updated_at
        repo.set_classification(s, d.id, "receipt", 0.8)
        repo.set_index_status(s, d.id, "indexed")
        s.commit()
        got = repo.get(s, d.id)
        assert (got.document_type, got.classification_confidence, got.index_status) == ("receipt", 0.8, "indexed")
        assert got.updated_at >= before
        repo.set_classification(s, d.id, "invoice", None)
        assert repo.get(s, d.id).classification_confidence is None
        assert repo.set_index_status(s, "missing", "failed") is None


def test_resolve_under_data_dir(tmp_path):
    assert repo.resolve_under_data_dir(tmp_path, "uploads/a.pdf") == (tmp_path / "uploads" / "a.pdf").resolve()
    for bad in ("../x", "uploads/../../x", "/etc/passwd", "C:\\Windows\\x", "C:/x", "\\\\srv\\share\\x", "", "a\x00b"):
        with pytest.raises(repo.PathEscapeError):
            repo.resolve_under_data_dir(tmp_path, bad)
