"""Property 28: stage retries and the job budget are bounded and converge to FAILED (task 16.11)."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

from app.models.document import Document
from app.repositories import jobs_repo
from app.services.job_runner import JobRunner
from app.services.stage_executor import PermanentStageError, StageExecutor
from tests.fixtures.db import new_test_db
from tests.integration.test_job_runner import _job
from tests.integration.test_stage_executor import FakeClock

pytestmark = pytest.mark.property

# One attempt: (virtual seconds it consumes, outcome)
_attempt = st.tuples(
    st.floats(min_value=0, max_value=50, allow_nan=False),
    st.sampled_from(["ok", "transient", "permanent"]),
)


# Feature: documind-ai, Property 28: Stage retries and the overall budget are bounded and converge to FAILED
# **Validates: Requirements 14.5, 21.4, 23.1**
@settings(max_examples=100, deadline=None)
@given(
    attempts=st.lists(_attempt, min_size=1, max_size=6),
    budget=st.integers(min_value=1, max_value=120),
    max_retries=st.integers(min_value=0, max_value=3),
    stage_timeout=st.integers(min_value=1, max_value=60),
)
def test_retries_and_budget_are_bounded_and_converge(attempts, budget, max_retries, stage_timeout):
    db = new_test_db()
    doc_id, job_id = _job(db)
    clock = FakeClock()
    settings_ = SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=budget, STAGE_MAX_RETRIES=max_retries)
    runner = JobRunner(db.session_factory, settings_, clock=clock.now)
    try:
        claimed = runner.claim(job_id)
        ex = StageExecutor(runner, settings_, sleep=clock.sleep, clock=clock.now)
        calls = []

        def fn(timeout):
            i = len(calls)
            calls.append(timeout)
            duration, outcome = attempts[min(i, len(attempts) - 1)]
            clock.t += timedelta(seconds=min(duration, timeout))
            if outcome == "permanent":
                raise PermanentStageError("nope")
            if outcome == "transient":
                raise RuntimeError("transient")
            return "done"

        res = ex.run_stage_with_retry(claimed, "ocr", fn, stage_timeout)

        # Bounded attempts and backoffs; never beyond the job deadline.
        assert len(calls) <= 1 + max_retries
        assert len(clock.sleeps) <= max_retries
        assert all(t <= stage_timeout for t in calls)
        assert clock.t <= claimed.deadline_at
        assert res.status in ("ok", "failed")

        with db.session_factory() as s:
            doc, job = s.get(Document, doc_id), jobs_repo.get(s, job_id)
            if res.status == "ok":
                assert (doc.status, job.status) == ("PROCESSING", "running")
            else:  # converges to FAILED with a recorded stage and reason
                assert (doc.status, job.status) == ("FAILED", "failed")
                assert doc.failed_stage == "ocr" and doc.last_error
                assert job.error_details == doc.last_error
    finally:
        runner.shutdown()
