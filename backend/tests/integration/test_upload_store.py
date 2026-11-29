"""Upload persistence, deduplication and rollback (task 15.5)."""
from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.models.document import Document
from app.repositories import documents_repo
from app.services import job_service
from app.services.upload_service import UploadFailed, store_upload, validate_upload
from tests.fixtures.fakes import make_pdf_bytes


def _settings(tmp_path):
    return SimpleNamespace(DATA_DIR=tmp_path, MAX_UPLOAD_MB=25, MAX_PDF_PAGES=100)


def _validated(tmp_path, data=None, name="My Secret Invoice.pdf"):
    return validate_upload(io.BytesIO(data or make_pdf_bytes(2)), name, _settings(tmp_path))


def _files(tmp_path, sub):
    d = tmp_path / sub
    return list(d.iterdir()) if d.exists() else []


def _rows(s):
    return s.scalar(select(func.count()).select_from(Document))


def test_new_upload_then_duplicate_returns_same_record(test_db, tmp_path):
    st = _settings(tmp_path)
    with test_db.session_factory() as s:
        first = store_upload(s, _validated(tmp_path), "My Secret Invoice.pdf", st, enqueue=job_service_enqueue)
        assert first.duplicate is False
        d = first.document
        assert d.status == "PENDING" and d.page_count == 2
        assert d.file_path.startswith("uploads/") and d.file_path.endswith(".pdf")
        assert "secret" not in d.file_path.lower() and "invoice" not in d.file_path.lower()
        assert documents_repo.resolve_under_data_dir(tmp_path, d.file_path).exists()
        assert job_service.queued_count(s) == 1

        second = store_upload(s, _validated(tmp_path), "other.pdf", st)
        assert second.duplicate is True and second.document.id == d.id
        assert _rows(s) == 1
    assert len(_files(tmp_path, "uploads")) == 1 and _files(tmp_path, "tmp") == []


def job_service_enqueue(session, document_id):
    return job_service.create_and_enqueue(session, document_id, "preprocessing")


def test_insert_race_returns_duplicate(test_db, tmp_path, monkeypatch):
    st = _settings(tmp_path)
    with test_db.session_factory() as s:
        winner = store_upload(s, _validated(tmp_path), "a.pdf", st).document
        real = documents_repo.get_by_hash
        calls = {"n": 0}

        def racy(session, h):
            calls["n"] += 1
            return None if calls["n"] == 1 else real(session, h)

        monkeypatch.setattr(documents_repo, "get_by_hash", racy)
        res = store_upload(s, _validated(tmp_path), "b.pdf", st)
        assert res.duplicate is True and res.document.id == winner.id
        assert _rows(s) == 1
    assert len(_files(tmp_path, "uploads")) == 1 and _files(tmp_path, "tmp") == []


@pytest.mark.parametrize("where", ["insert", "enqueue"])
def test_failure_leaves_no_file_and_no_row(test_db, tmp_path, monkeypatch, where):
    st = _settings(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("db down")

    enqueue = None
    if where == "insert":
        monkeypatch.setattr(documents_repo, "create", boom)
    else:
        enqueue = boom
    with test_db.session_factory() as s:
        with pytest.raises(UploadFailed):
            store_upload(s, _validated(tmp_path), "a.pdf", st, enqueue=enqueue)
        assert _rows(s) == 0
    assert _files(tmp_path, "uploads") == [] and _files(tmp_path, "tmp") == []
