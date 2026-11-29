"""Property 44: the startup sweep leaves no stale PROCESSING document or unsafe unfinished job (task 16.12)."""
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import select

from app.models.processing_job import ProcessingJob
from app.repositories import documents_repo, jobs_repo
from app.services.job_runner import JobRunner
from app.services.status_service import Status, StatusTransitionService
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

STAGES = ("preprocessing", "ocr", "classification", "extraction", "validation", "indexing")

# (document status, job status or None). A queued job is only ever created for PENDING/PROCESSING documents.
_combo = st.one_of(
    st.tuples(st.just("PENDING"), st.sampled_from((None, "queued"))),
    st.tuples(st.just("PROCESSING"), st.sampled_from((None, "queued", "running", "failed", "succeeded"))),
    st.tuples(st.sampled_from(("COMPLETED", "NEEDS_REVIEW", "FAILED", "APPROVED")),
              st.sampled_from((None, "queued", "running", "failed", "succeeded"))),
)


def _make(s, n, status, job, stage):
    d = documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
        mime_type="application/pdf", file_size=1,
    )
    svc = StatusTransitionService()
    if status != "PENDING":
        svc.transition(s, d.id, Status.PROCESSING, actor="api")
        if status == "FAILED":
            svc.transition(s, d.id, Status.FAILED, actor="worker", failed_stage="ocr", last_error="x")
        elif status == "COMPLETED":
            svc.transition(s, d.id, Status.COMPLETED, actor="worker")
        elif status in ("NEEDS_REVIEW", "APPROVED"):
            svc.transition(s, d.id, Status.NEEDS_REVIEW, actor="worker", review_reason="low_confidence")
            if status == "APPROVED":
                svc.transition(s, d.id, Status.APPROVED, actor="user")
    job_id = None
    if job:
        j = jobs_repo.create(s, document_id=d.id, start_stage="preprocessing")
        jobs_repo.update_progress(
            s, j.id, status=job, current_stage=stage if job == "running" else None,
            stage_progress={st_: {} for st_ in STAGES[: STAGES.index(stage) + 1]} if job != "queued" else {},
        )
        job_id = j.id
    return d.id, job_id


# Feature: documind-ai, Property 44: Startup sweep leaves no stale PROCESSING document and no unfinished job that is not safely queued
# **Validates: Requirements 23.3, 23.8, 14.10**
@settings(max_examples=100, deadline=None)
@given(items=st.lists(st.tuples(_combo, st.sampled_from(STAGES)), min_size=1, max_size=8))
def test_startup_sweep_leaves_no_stale_state(items):
    db = new_test_db()
    with db.session_factory() as s:
        made = [(_make(s, i, st_, job, stage), st_, job) for i, ((st_, job), stage) in enumerate(items)]
        s.commit()

    ran = []
    runner = JobRunner(db.session_factory, SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=60))
    runner.enqueue = ran.append
    result = runner.startup_sweep()
    runner.shutdown(wait=True)

    expected_requeued = {jid for (_, jid), st_, job in made if st_ == "PENDING" and job == "queued"}
    with db.session_factory() as s:
        assert not s.scalars(select(documents_repo.Document).where(documents_repo.Document.status == "PROCESSING")).all()
        unfinished = s.scalars(
            select(ProcessingJob).where(ProcessingJob.status.in_(("queued", "running")))
        ).all()
        for j in unfinished:
            # the only unfinished jobs left are queued jobs of PENDING documents, and each was re-submitted
            assert j.status == "queued"
            assert documents_repo.get(s, j.document_id).status == "PENDING"
        assert {j.id for j in unfinished} == expected_requeued
        for (doc_id, _), st_, job in made:
            d = documents_repo.get(s, doc_id)
            if st_ == "PROCESSING":
                assert d.status == "FAILED" and d.failed_stage in STAGES and d.last_error
            else:
                assert d.status == st_  # every other status is untouched
    assert set(ran) == expected_requeued and len(ran) == len(expected_requeued)
    assert set(result["requeued"]) == expected_requeued

    # a second sweep is a no-op apart from re-submitting the same safely queued jobs
    ran.clear()
    runner2 = JobRunner(db.session_factory, SimpleNamespace(MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=60))
    runner2.enqueue = ran.append
    again = runner2.startup_sweep()
    runner2.shutdown(wait=True)
    assert again["failed_jobs"] == [] and again["failed_documents"] == []
    assert set(again["requeued"]) == expected_requeued
