"""Property 46: deleting a PROCESSING document is rejected and changes nothing (task 17.7)."""
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import inspect, text

from app.core.errors import ConflictError, NotFoundError
from app.models.document import Document
from app.repositories import documents_repo, jobs_repo
from app.services import document_service
from app.services.deletion_registry import DeletionRegistry
from app.services.job_runner import JobRunner
from app.services.status_service import Status, StatusTransitionService
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property


class _Vectors:
    def __init__(self):
        self.deleted: list[str] = []

    def delete_document(self, document_id):
        self.deleted.append(document_id)


def _snapshot(db, data_dir):
    """Every row of every table that has a document_id column, plus every file under data_dir."""
    insp = inspect(db.engine)
    rows = {}
    with db.engine.connect() as c:
        for table in sorted(insp.get_table_names()):
            if any(col["name"] == "document_id" for col in insp.get_columns(table)) or table == "documents":
                rows[table] = sorted(map(repr, c.execute(text(f'SELECT * FROM "{table}"')).fetchall()))
    files = {str(p.relative_to(data_dir)): p.read_bytes() for p in sorted(data_dir.rglob("*")) if p.is_file()}
    return rows, files


def _seed(db, data_dir, name, status, with_queued_job):
    (data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    with db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename=f"{name}.pdf", file_path=f"uploads/{name}.pdf", file_hash=f"h-{name}",
            mime_type="application/pdf", file_size=3,
        )
        if status != "PENDING":
            StatusTransitionService().transition(s, d.id, Status.PROCESSING, actor="api")
        job = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing") if with_queued_job else None
        s.commit()
        doc_id, job_id = d.id, job.id if job else None
    (data_dir / "uploads" / f"{name}.pdf").write_bytes(b"pdf")
    (data_dir / "processed" / doc_id).mkdir(parents=True)
    (data_dir / "processed" / doc_id / "page_1.png").write_bytes(b"png")
    (data_dir / "extracted").mkdir(exist_ok=True)
    (data_dir / "extracted" / f"{doc_id}.json").write_text("{}", encoding="utf-8")
    return doc_id, job_id


def _delete(db, doc_id, registry, vectors, data_dir):
    with db.session_factory() as s:
        document_service.delete_document(
            s, doc_id, registry=registry, vector_store=vectors, data_dir=data_dir
        )


def _runner(db, registry):
    return JobRunner(
        db.session_factory, SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=60), deletion_registry=registry
    )


# Feature: documind-ai, Property 46: Deleting a PROCESSING document is rejected and changes nothing
# **Validates: Requirements 23.5, 2.6**
@settings(max_examples=100, deadline=None)
@given(with_job=st.booleans(), other_status=st.sampled_from(("PENDING", "PROCESSING")))
def test_delete_processing_is_409_and_changes_nothing(tmp_path_factory, with_job, other_status):
    data_dir = tmp_path_factory.mktemp("data")
    db = new_test_db()
    target, _ = _seed(db, data_dir, "target", "PROCESSING", with_job)
    _seed(db, data_dir, "other", other_status, True)
    before = _snapshot(db, data_dir)
    vectors = _Vectors()
    registry = DeletionRegistry()

    with pytest.raises(ConflictError) as exc:
        _delete(db, target, registry, vectors, data_dir)
    assert exc.value.status == 409 and "PROCESSING" in str(exc.value)

    assert _snapshot(db, data_dir) == before
    assert vectors.deleted == []
    assert not registry.is_deleting(target)
    with db.session_factory() as s:
        assert s.get(Document, target).status == "PROCESSING"


# Feature: documind-ai, Property 46: Deleting a PROCESSING document is rejected and changes nothing
# **Validates: Requirements 23.5, 2.6**
@settings(max_examples=100, deadline=None)
@given(delete_state=st.sampled_from(("deleted", "being_deleted")), other_queued=st.booleans())
def test_delete_wins_race_so_worker_claim_skips_without_writes(tmp_path_factory, delete_state, other_queued):
    data_dir = tmp_path_factory.mktemp("data")
    db = new_test_db()
    doc_id, job_id = _seed(db, data_dir, "target", "PENDING", True)
    other_id, other_job = _seed(db, data_dir, "other", "PENDING", other_queued)
    registry = DeletionRegistry()
    runner = _runner(db, registry)

    if delete_state == "deleted":
        _delete(db, doc_id, registry, _Vectors(), data_dir)
        before = _snapshot(db, data_dir)
        assert runner.claim(job_id) is None
        assert _snapshot(db, data_dir) == before
        with db.session_factory() as s:
            assert s.get(Document, doc_id) is None
            assert jobs_repo.get(s, job_id) is None
    else:  # the delete holds the id: the row still exists but the worker must not touch it
        with registry.deleting(doc_id):
            before = _snapshot(db, data_dir)
            assert runner.claim(job_id) is None
            assert _snapshot(db, data_dir) == before
        with db.session_factory() as s:
            assert jobs_repo.get(s, job_id).status == "queued"
            assert s.get(Document, doc_id).status == "PENDING"

    # the other document's job is still claimable
    if other_job:
        claimed = runner.claim(other_job)
        assert claimed is not None and claimed.document_id == other_id
    runner.shutdown(wait=True)


def test_delete_unknown_document_is_not_found(tmp_path):
    db = new_test_db()
    with pytest.raises(NotFoundError):
        _delete(db, "missing", DeletionRegistry(), _Vectors(), tmp_path)
