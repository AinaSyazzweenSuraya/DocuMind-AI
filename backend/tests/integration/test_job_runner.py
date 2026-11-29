"""JobRunner worker pool and claim (task 16.4)."""
import threading
from types import SimpleNamespace

from app.models.document import Document
from app.repositories import documents_repo, jobs_repo
from app.services import job_service
from app.services.job_runner import JobRunner
from app.services.status_service import Status, StatusTransitionService


def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )


def _settings(n=1, budget=600):
    return SimpleNamespace(MAX_CONCURRENT_JOBS=n, JOB_BUDGET_S=budget)


def _job(db, n=1, stage="preprocessing", status=None):
    with db.session_factory() as s:
        d = _doc(s, n)
        if status:
            d.status = "PENDING"
            s.flush()
            StatusTransitionService().transition(s, d.id, Status.PROCESSING, actor="api")
        j = job_service.create_and_enqueue(s, d.id, stage)
        s.commit()
        return d.id, j.id


def test_at_most_max_concurrent_jobs_run_at_once(test_db):
    ids = [_job(test_db, n)[1] for n in range(4)]
    lock = threading.Lock()
    state = {"cur": 0, "peak": 0}
    two_running = threading.Event()
    release = threading.Event()

    def execute(runner, claimed):
        with lock:
            state["cur"] += 1
            state["peak"] = max(state["peak"], state["cur"])
            if state["cur"] == 2:
                two_running.set()
        release.wait(5)
        with lock:
            state["cur"] -= 1

    runner = JobRunner(test_db.session_factory, _settings(2), executor=execute)
    futures = [runner.enqueue(i) for i in ids]
    assert two_running.wait(5)
    with test_db.session_factory() as s:
        statuses = sorted(jobs_repo.get(s, i).status for i in ids)
    assert statuses == ["queued", "queued", "running", "running"]
    release.set()
    for f in futures:
        f.result(5)
    runner.shutdown()
    assert state["peak"] == 2


def test_claim_sets_running_fields_and_moves_pending_to_processing(test_db):
    doc_id, job_id = _job(test_db)
    with test_db.session_factory() as s:
        assert s.get(Document, doc_id).status == "PENDING"  # queued upload stays PENDING
    runner = JobRunner(test_db.session_factory, _settings(budget=100))
    claimed = runner.claim(job_id)
    runner.shutdown()
    assert claimed.document_id == doc_id and claimed.start_stage == "preprocessing"
    with test_db.session_factory() as s:
        j = jobs_repo.get(s, job_id)
        assert j.status == "running" and j.started_at and j.heartbeat_at
        assert (j.deadline_at - j.started_at).total_seconds() == 100
        assert s.get(Document, doc_id).status == "PROCESSING"


def test_queued_rerun_document_is_already_processing_and_claim_makes_no_transition(test_db):
    doc_id, job_id = _job(test_db, status="PROCESSING")
    with test_db.session_factory() as s:
        assert s.get(Document, doc_id).status == "PROCESSING"
        before = s.execute(Document.__table__.select().where(Document.id == doc_id)).mappings().first()["updated_at"]
    runner = JobRunner(test_db.session_factory, _settings())
    assert runner.claim(job_id) is not None
    runner.shutdown()
    with test_db.session_factory() as s:
        row = s.execute(Document.__table__.select().where(Document.id == doc_id)).mappings().first()
        assert row["status"] == "PROCESSING" and row["updated_at"] == before
        assert jobs_repo.get(s, job_id).status == "running"


def test_deleted_or_deleting_document_is_skipped_without_writes(test_db):
    doc_id, job_id = _job(test_db)
    runner = JobRunner(test_db.session_factory, _settings())
    with runner.deletion_registry.deleting(doc_id):
        assert runner.claim(job_id) is None
    with test_db.session_factory() as s:
        assert jobs_repo.get(s, job_id).status == "queued"
        assert s.get(Document, doc_id).status == "PENDING"
        s.delete(s.get(Document, doc_id))
        s.commit()
    assert runner.claim(job_id) is None
    assert runner.claim("missing") is None
    runner.shutdown()


def test_worker_sessions_differ_from_request_session(test_db):
    _, job_id = _job(test_db)
    seen = []

    def execute(runner, claimed):
        with runner.session() as a:
            seen.append(a)
        with runner.session() as b:
            seen.append(b)

    runner = JobRunner(test_db.session_factory, _settings(), executor=execute)
    with test_db.session_factory() as request_session:
        runner.enqueue(job_id).result(5)
        runner.shutdown()
        assert len(seen) == 2
        assert all(x is not request_session for x in seen) and seen[0] is not seen[1]
