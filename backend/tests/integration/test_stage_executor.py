"""Stage executor: retries, budget, fencing (task 16.5)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.models.document import Document
from app.repositories import jobs_repo
from app.services.job_runner import JobRunner
from app.services.stage_executor import PermanentStageError, StageExecutor, StageTimeout
from tests.integration.test_job_runner import _job

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self):
        self.t = T0
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += timedelta(seconds=s)


def _setup(db, budget=600):
    doc_id, job_id = _job(db)
    clock = FakeClock()
    settings = SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=budget, STAGE_MAX_RETRIES=3)
    runner = JobRunner(db.session_factory, settings, clock=clock.now)
    claimed = runner.claim(job_id)
    ex = StageExecutor(runner, settings, sleep=clock.sleep, clock=clock.now)
    return runner, ex, claimed, clock, doc_id, job_id


def _state(db, doc_id, job_id):
    with db.session_factory() as s:
        d, j = s.get(Document, doc_id), jobs_repo.get(s, job_id)
        return d.status, d.failed_stage, d.last_error, j.status, j.error_details, j.stage_progress


def test_initial_attempt_plus_three_retries_then_failed(test_db):
    runner, ex, claimed, clock, doc_id, job_id = _setup(test_db)
    calls = []

    def boom(timeout):
        calls.append(timeout)
        raise StageTimeout("slow")

    res = ex.run_stage_with_retry(claimed, "ocr", boom, 30)
    runner.shutdown()
    assert res.status == "failed" and len(calls) == 4
    assert clock.sleeps == [1.0, 2.0, 4.0]
    status, stage, err, jstatus, jerr, prog = _state(test_db, doc_id, job_id)
    assert (status, stage, jstatus) == ("FAILED", "ocr", "failed")
    assert "slow" in err and jerr == err and prog["ocr"]["attempts"] == 4


def test_recovered_retry_continues(test_db):
    runner, ex, claimed, clock, doc_id, job_id = _setup(test_db)
    n = {"c": 0}

    def flaky(timeout):
        n["c"] += 1
        if n["c"] < 3:
            raise RuntimeError("transient")
        return "done"

    res = ex.run_stage_with_retry(claimed, "ocr", flaky, 30)
    runner.shutdown()
    assert (res.status, res.value) == ("ok", "done")
    status, *_rest, jstatus, _e, prog = _state(test_db, doc_id, job_id)
    assert status == "PROCESSING" and jstatus == "running" and prog["ocr"]["status"] == "succeeded"


def test_budget_exceeded_fails_with_budget_message(test_db):
    runner, ex, claimed, clock, doc_id, job_id = _setup(test_db, budget=3)
    res = ex.run_stage_with_retry(claimed, "extraction", lambda t: (_ for _ in ()).throw(RuntimeError("x")), 120)
    runner.shutdown()
    assert res.status == "failed" and "budget" in res.error
    status, stage, err, *_ = _state(test_db, doc_id, job_id)
    assert (status, stage) == ("FAILED", "extraction") and "budget" in err


def test_attempt_timeout_is_capped_by_remaining_budget(test_db):
    runner, ex, claimed, clock, *_ = _setup(test_db, budget=10)
    seen = []
    ex.run_stage_with_retry(claimed, "ocr", lambda t: seen.append(t), 30)
    runner.shutdown()
    assert seen == [10]


def test_real_timeout_is_raised_and_permanent_error_is_not_retried(test_db):
    import time

    runner, ex, claimed, clock, *_ = _setup(test_db)
    res = ex.run_stage_with_retry(claimed, "ocr", lambda t: time.sleep(0.3), 0.05)
    assert res.status == "failed" and "StageTimeout" in res.error and len(clock.sleeps) == 3
    runner.shutdown()


def test_permanent_error_not_retried(test_db):
    runner, ex, claimed, clock, *_ = _setup(test_db)
    calls = []

    def bad(t):
        calls.append(1)
        raise PermanentStageError("nope")

    assert ex.run_stage_with_retry(claimed, "ocr", bad, 30).status == "failed"
    runner.shutdown()
    assert len(calls) == 1 and clock.sleeps == []


def test_fenced_write_after_job_failed_is_discarded(test_db):
    runner, ex, claimed, clock, doc_id, job_id = _setup(test_db)
    with test_db.session_factory() as s:  # e.g. the watchdog failed the job meanwhile
        jobs_repo.update_progress(s, job_id, status="failed")
        s.commit()
    written = []
    ok, _ = ex.fenced_write(claimed, lambda s: written.append(1))
    res = ex.run_stage_with_retry(claimed, "ocr", lambda t: "late", 30)
    runner.shutdown()
    assert not ok and written == [] and res.status == "fenced"
    assert _state(test_db, doc_id, job_id)[0] == "PROCESSING"  # Document untouched by the late worker


def test_uploaded_file_kept_and_heartbeat_updated(test_db):
    runner, ex, claimed, clock, doc_id, job_id = _setup(test_db)
    clock.t += timedelta(seconds=5)
    assert ex.heartbeat(claimed, "ocr", pages_done=1, pages_total=2)
    ex.run_stage_with_retry(claimed, "ocr", lambda t: (_ for _ in ()).throw(RuntimeError("x")), 30)
    runner.shutdown()
    with test_db.session_factory() as s:
        j = jobs_repo.get(s, job_id)
        assert j.current_stage == "ocr" and j.stage_progress["ocr"]["pages_total"] == 2
        assert s.get(Document, doc_id).file_path == "u/1.pdf"
