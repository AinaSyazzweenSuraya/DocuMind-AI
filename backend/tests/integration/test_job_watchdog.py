"""JobWatchdog: stuck jobs are failed, healthy ones untouched, late writes fenced (task 16.16)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.config import Settings
from app.models.document import Document
from app.repositories import audit_log_repo, jobs_repo
from app.services import retry_service
from app.services.job_runner import JobRunner
from app.services.job_watchdog import JobWatchdog
from app.services.stage_executor import StageExecutor
from tests.integration.test_job_runner import _job

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
STUCK = 120


class Clock:
    def __init__(self):
        self.t = T0

    def now(self):
        return self.t

    def advance(self, s):
        self.t += timedelta(seconds=s)


def _env(db, n_jobs=1, budget=600):
    clock = Clock()
    settings = SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=budget, STAGE_MAX_RETRIES=3, STUCK_JOB_S=STUCK)
    runner = JobRunner(db.session_factory, settings, clock=clock.now)
    ids = [_job(db, n) for n in range(n_jobs)]
    claimed = [runner.claim(j) for _, j in ids]
    wd = JobWatchdog(runner, settings, clock=clock.now)
    return runner, wd, clock, ids, claimed, settings


def _doc_job(db, doc_id, job_id):
    with db.session_factory() as s:
        return s.get(Document, doc_id), jobs_repo.get(s, job_id)


def test_stale_heartbeat_job_failed_with_running_stage(test_db):
    runner, wd, clock, [(doc_id, job_id)], [claimed], _ = _env(test_db)
    with test_db.session_factory() as s:
        jobs_repo.update_progress(s, job_id, current_stage="ocr", heartbeat_at=T0)
        s.commit()
    clock.advance(STUCK + 1)
    assert wd.tick() == [job_id]
    runner.shutdown()
    doc, job = _doc_job(test_db, doc_id, job_id)
    assert (doc.status, doc.failed_stage) == ("FAILED", "ocr")
    assert job.status == "failed" and "no progress" in job.error_details
    with test_db.session_factory() as s:
        assert any(r.new_state == "FAILED" and r.actor == "system" for r in audit_log_repo.list_for_document(s, doc_id))


def test_deadline_passed_job_failed_even_with_fresh_heartbeat(test_db):
    runner, wd, clock, [(doc_id, job_id)], _, _ = _env(test_db, budget=60)
    clock.advance(61)
    with test_db.session_factory() as s:
        jobs_repo.touch_heartbeat(s, job_id, clock.now())
        s.commit()
    assert wd.tick() == [job_id]
    runner.shutdown()
    doc, job = _doc_job(test_db, doc_id, job_id)
    assert doc.status == "FAILED" and doc.failed_stage == "preprocessing"
    assert "budget" in job.error_details


def test_healthy_job_untouched(test_db):
    runner, wd, clock, [(doc_id, job_id)], _, _ = _env(test_db)
    clock.advance(STUCK - 10)
    assert wd.tick() == []
    runner.shutdown()
    doc, job = _doc_job(test_db, doc_id, job_id)
    assert doc.status == "PROCESSING" and job.status == "running"


def test_late_worker_write_discarded_and_retry_gets_fresh_budget(test_db):
    runner, wd, clock, [(doc_id, job_id)], [claimed], settings = _env(test_db)
    clock.advance(STUCK + 1)
    assert wd.tick() == [job_id]
    ex = StageExecutor(runner, settings, clock=clock.now)
    written = []
    ok, _ = ex.fenced_write(claimed, lambda s: written.append(1))
    assert not ok and written == []
    assert _doc_job(test_db, doc_id, job_id)[0].status == "FAILED"

    with test_db.session_factory() as s:
        new_job = retry_service.start_retry(s, doc_id)
        s.commit()
        new_id = new_job.id
    claimed2 = runner.claim(new_id)
    runner.shutdown()
    assert claimed2.deadline_at == clock.now() + timedelta(seconds=settings.JOB_BUDGET_S)


def test_stuck_job_s_read_from_settings(monkeypatch):
    required = {
        "DATABASE_URL": "sqlite:///x.db", "OLLAMA_BASE_URL": "http://localhost:11434", "OLLAMA_MODEL": "m",
        "EMBEDDING_MODEL": "e", "QDRANT_LOCAL_PATH": "q", "CORS_ALLOWED_ORIGINS": "http://localhost:3000",
    }
    for k, v in required.items():
        monkeypatch.setenv(k, v)
    assert Settings.model_fields["STUCK_JOB_S"].default == 720
    monkeypatch.setenv("STUCK_JOB_S", "300")
    assert Settings(_env_file=None).STUCK_JOB_S == 300


def test_watchdog_thread_start_stop():
    wd = JobWatchdog(SimpleNamespace(), SimpleNamespace(STUCK_JOB_S=1), interval_s=3600)
    wd.start()
    wd.stop()
    assert wd._thread is None
