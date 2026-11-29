"""processing_jobs and audit_log models, migration 0003 and repositories (task 5.4)."""
from datetime import datetime, timedelta, timezone
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.db.session import Base
from app.repositories import audit_log_repo, documents_repo, jobs_repo
NOW = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
TABLES = {"processing_jobs", "audit_log"}
def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )
def test_migration_matches_model(test_db):
    def inc(o, n, t, r, cmp):  # noqa: ANN001
        if t == "table":
            return n in TABLES
        return getattr(getattr(o, "table", None), "name", None) in TABLES
    with test_db.engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"include_object": inc}), Base.metadata)
    assert diff == []
def test_active_index_is_partial_in_sqlite(test_db):
    with test_db.engine.connect() as c:
        sql = c.execute(text("SELECT sql FROM sqlite_master WHERE name='ux_jobs_active'")).scalar()
    assert "WHERE status IN ('queued','running')" in sql
def test_second_active_job_violates_index(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        j = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        with pytest.raises(IntegrityError):
            jobs_repo.create(s, document_id=d.id, start_stage="extraction")
        s.rollback()
    with test_db.session_factory() as s:
        d = _doc(s, 2)
        j = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        jobs_repo.update_progress(s, j.id, status="running")
        with pytest.raises(IntegrityError):
            jobs_repo.create(s, document_id=d.id, start_stage="extraction")
def test_finished_jobs_do_not_block_new_job(test_db):
    with test_db.session_factory() as s:
        d1, d2 = _doc(s, 1), _doc(s, 2)
        j1 = jobs_repo.create(s, document_id=d1.id, start_stage="preprocessing")
        jobs_repo.update_progress(s, j1.id, status="succeeded", finished_at=NOW)
        j2 = jobs_repo.create(s, document_id=d1.id, start_stage="extraction")
        jobs_repo.update_progress(s, j2.id, status="failed", finished_at=NOW)
        j3 = jobs_repo.create(s, document_id=d1.id, start_stage="extraction")
        other = jobs_repo.create(s, document_id=d2.id, start_stage="preprocessing")  # other document
        s.commit()
        assert j3.status == "queued" and other.status == "queued"
@pytest.mark.parametrize("over", [{"status": "bogus"}, {"start_stage": "decide"}, {"job_type": "x"}, {"attempt": -1}])
def test_job_check_constraints(test_db, over):
    with test_db.session_factory() as s:
        d = _doc(s)
        s.commit()
        row = dict(id="j", document_id=d.id, start_stage="preprocessing", created_at="2025-01-01T00:00:00+00:00")
        row.update(over)
        cols, vals = ", ".join(row), ", ".join(f":{k}" for k in row)
        with pytest.raises(IntegrityError):
            s.execute(text(f"INSERT INTO processing_jobs ({cols}) VALUES ({vals})"), row)
def test_cascade_delete_removes_jobs_and_audit(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        audit_log_repo.add(s, d.id, previous_state="PENDING", new_state="PROCESSING", actor="system", reason="upload")
        s.commit()
        assert s.execute(text("PRAGMA foreign_keys")).scalar() == 1
        s.execute(text("DELETE FROM documents WHERE id = :i"), {"i": d.id})
        s.commit()
        assert s.execute(text("SELECT count(*) FROM processing_jobs")).scalar() == 0
        assert s.execute(text("SELECT count(*) FROM audit_log")).scalar() == 0
def test_fk_rejects_unknown_document(test_db):
    with test_db.session_factory() as s:
        with pytest.raises(IntegrityError):
            jobs_repo.create(s, document_id="missing", start_stage="preprocessing")
def test_create_defaults_get_and_list_newest_first(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        a = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        assert a.status == "queued" and a.job_type == "pipeline" and a.stage_progress == {} and a.attempt == 0
        jobs_repo.update_progress(s, a.id, status="succeeded")
        b = jobs_repo.create(s, document_id=d.id, start_stage="extraction")
        s.commit()
        assert jobs_repo.get(s, a.id).id == a.id and jobs_repo.get(s, "nope") is None
        assert [j.id for j in jobs_repo.list_by_document(s, d.id)] == [b.id, a.id]
        assert jobs_repo.list_by_document(s, "other") == []
def test_update_progress_sets_fields_and_heartbeat(test_db):
    sp = {"ocr": {"status": "running", "attempts": 1, "pages_done": 2, "pages_total": 5}}
    with test_db.session_factory() as s:
        d = _doc(s)
        j = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        jobs_repo.update_progress(
            s, j.id, status="running", current_stage="ocr", stage_progress=sp, attempt=1,
            started_at=NOW, deadline_at=NOW + timedelta(minutes=10), heartbeat_at=NOW,
        )
        s.commit()
    with test_db.session_factory() as s:
        j = jobs_repo.get(s, j.id)
        assert (j.status, j.current_stage, j.attempt, j.stage_progress) == ("running", "ocr", 1, sp)
        assert j.heartbeat_at == NOW and j.deadline_at == NOW + timedelta(minutes=10)
        jobs_repo.update_progress(s, j.id, error_details="boom")  # unspecified fields untouched
        assert j.status == "running" and j.error_details == "boom" and j.heartbeat_at > NOW
        assert jobs_repo.touch_heartbeat(s, j.id, NOW).heartbeat_at == NOW
        assert jobs_repo.update_progress(s, "nope", status="failed") is None
def test_count_queued_counts_only_queued(test_db):
    with test_db.session_factory() as s:
        assert jobs_repo.count_queued(s) == 0
        ids = [jobs_repo.create(s, document_id=_doc(s, n).id, start_stage="preprocessing").id for n in range(4)]
        jobs_repo.update_progress(s, ids[0], status="running")
        jobs_repo.update_progress(s, ids[1], status="succeeded")
        assert jobs_repo.count_queued(s) == 2
def test_list_stale_running_by_deadline_and_heartbeat(test_db):
    timeout = timedelta(seconds=60)
    with test_db.session_factory() as s:
        def mk(n, **kw):
            j = jobs_repo.create(s, document_id=_doc(s, n).id, start_stage="preprocessing")
            jobs_repo.update_progress(s, j.id, status=kw.pop("status", "running"), **kw)
            return j.id
        fresh = mk(1, started_at=NOW, heartbeat_at=NOW, deadline_at=NOW + timedelta(minutes=5))
        past_deadline = mk(2, started_at=NOW, heartbeat_at=NOW, deadline_at=NOW - timedelta(seconds=1))
        stale_beat = mk(3, started_at=NOW, heartbeat_at=NOW - timedelta(seconds=61), deadline_at=NOW + timedelta(minutes=5))
        no_beat = mk(4, started_at=NOW - timedelta(seconds=120), deadline_at=NOW + timedelta(minutes=5))
        jobs_repo.get(s, no_beat).heartbeat_at = None  # never beat: falls back to started_at
        s.flush()
        queued = mk(5, status="queued", heartbeat_at=NOW - timedelta(hours=1), deadline_at=NOW - timedelta(hours=1))
        done = mk(6, status="succeeded", heartbeat_at=NOW - timedelta(hours=1), deadline_at=NOW - timedelta(hours=1))
        got = {j.id for j in jobs_repo.list_stale_running(s, NOW, timeout)}
    assert got == {past_deadline, stale_beat, no_beat}
    assert not {fresh, queued, done} & got
def test_audit_add_and_list(test_db):
    with test_db.session_factory() as s:
        d, other = _doc(s, 1), _doc(s, 2)
        j = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        a = audit_log_repo.add(s, d.id, previous_state="PENDING", new_state="PROCESSING", actor="system",
                               reason="ocr", job_id=j.id, created_at=NOW)
        b = audit_log_repo.add(s, d.id, previous_state="PROCESSING", new_state="NEEDS_REVIEW", actor="system",
                               reason="classified", review_reason="low_confidence", created_at=NOW)
        c = audit_log_repo.add(s, d.id, previous_state="NEEDS_REVIEW", new_state="FAILED", actor="system", reason="x",
                               failed_stage="ocr", details={"cleared": {"review_reason": "low_confidence"}},
                               created_at=NOW + timedelta(seconds=1))
        audit_log_repo.add(s, other.id, previous_state="PENDING", new_state="PROCESSING", actor="u", reason="r")
        s.commit()
    with test_db.session_factory() as s:
        rows = audit_log_repo.list_for_document(s, d.id)
        assert [r.id for r in rows] == [a.id, b.id, c.id]
        assert rows[0].job_id == j.id and rows[0].details is None and rows[0].created_at == NOW
        assert rows[1].review_reason == "low_confidence" and rows[2].failed_stage == "ocr"
        assert rows[2].details == {"cleared": {"review_reason": "low_confidence"}}
        assert audit_log_repo.list_for_document(s, "none") == []
