"""Job service (task 16.1)."""
import pytest

from app.core.errors import ConflictError, NotFoundError
from app.repositories import documents_repo
from app.services import job_service

PROGRESS_KEYS = {"status", "attempts", "started_at", "finished_at", "error", "pages_done", "pages_total"}


def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )


def test_create_get_and_queue_count(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        j = job_service.create_and_enqueue(s, d.id, "extraction")
        s.commit()
        assert (j.status, j.start_stage) == ("queued", "extraction")
        assert job_service.get(s, j.id).id == j.id
        assert job_service.queued_count(s) == 1
        with pytest.raises(NotFoundError):
            job_service.get(s, "nope")
        with pytest.raises(ValueError):
            job_service.create_and_enqueue(s, d.id, "bogus")


def test_one_active_job_rule_keeps_session_usable(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        j = job_service.create_and_enqueue(s, d.id, "preprocessing")
        with pytest.raises(ConflictError):
            job_service.create_and_enqueue(s, d.id, "extraction")
        job_service.update_progress(s, j.id, status="running")
        with pytest.raises(ConflictError):
            job_service.create_and_enqueue(s, d.id, "extraction")
        job_service.update_progress(s, j.id, status="succeeded")
        again = job_service.create_and_enqueue(s, d.id, "extraction")
        s.commit()
        assert again.status == "queued"


def test_listing_newest_first(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        a = job_service.create_and_enqueue(s, d.id, "preprocessing")
        job_service.update_progress(s, a.id, status="failed")
        b = job_service.create_and_enqueue(s, d.id, "extraction")
        job_service.update_progress(s, b.id, status="succeeded")
        c = job_service.create_and_enqueue(s, d.id, "extraction")
        s.commit()
        assert [j.id for j in job_service.list_for_document(s, d.id)] == [c.id, b.id, a.id]


def test_stage_progress_shape_and_heartbeat(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        j = job_service.create_and_enqueue(s, d.id, "preprocessing")
        job_service.update_stage_progress(s, j.id, "ocr", status="running", attempts=1, pages_done=2, pages_total=5)
        job_service.update_stage_progress(s, j.id, "ocr", pages_done=3)
        job_service.update_stage_progress(s, j.id, "preprocessing", status="succeeded", attempts=1)
        s.commit()
    with test_db.session_factory() as s:
        j = job_service.get(s, j.id)
        assert set(j.stage_progress) == {"ocr", "preprocessing"}
        assert set(j.stage_progress["ocr"]) == PROGRESS_KEYS
        assert j.stage_progress["ocr"]["pages_done"] == 3 and j.stage_progress["ocr"]["pages_total"] == 5
        assert j.stage_progress["ocr"]["status"] == "running" and j.current_stage == "preprocessing"
        assert j.heartbeat_at is not None
        before = j.heartbeat_at
        assert job_service.heartbeat(s, j.id).heartbeat_at >= before
        with pytest.raises(ValueError):
            job_service.update_stage_progress(s, j.id, "ocr", bogus=1)
        assert job_service.update_stage_progress(s, "nope", "ocr", status="running") is None
