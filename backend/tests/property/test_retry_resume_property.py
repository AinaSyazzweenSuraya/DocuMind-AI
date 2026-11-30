"""Property 51: Retry resumes at the failed stage and repeats no earlier stage (task 39.4).

Fakes only (FakeOcrEngine, FakeEmbedder, InMemoryVectorStore, FakeClassifier, FakeExtractor, FakeValidator). A first
run is made to fail at the generated stage (or the failure is set by the startup sweep or the watchdog), then
``retry_service.start_retry`` queues a job and a second run with fresh fakes is observed.
"""
from __future__ import annotations

import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import select, update

from app.core.errors import ConflictError, NotFoundError
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from app.repositories import (
    document_chunks_repo, documents_repo, extraction_records_repo, jobs_repo, ocr_results_repo,
)
from app.services import job_service, retry_service
from app.services.ai.classify import ClassificationResult
from app.services.ai.embed import EmbeddingError
from app.services.ai.extract import ExtractionOutcome
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.validate import ValidationRuleResult
from app.services.indexing_service import Indexer
from app.services.job_runner import JobRunner
from app.services.job_watchdog import JobWatchdog
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from app.services.status_service import Status, StatusTransitionService
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import (
    FakeClassifier, FakeEmbedder, FakeExtractor, FakeOcrEngine, FakeValidator, InMemoryVectorStore, make_pdf_bytes,
)

pytestmark = pytest.mark.property

ORDER = job_service.PIPELINE_ORDER
_GARBAGE = b"this is not a pdf"


def _settings(data_dir: Path):
    return SimpleNamespace(
        DATA_DIR=data_dir, OCR_MAX_SIDE_PX=2600, OCR_ENGINE="paddleocr", OCR_PAGE_TIMEOUT_S=30,
        MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=600, STUCK_JOB_S=10, STAGE_MAX_RETRIES=0, CONFIDENCE_THRESHOLD=0.7,
        OLLAMA_MODEL="test-model", EXTRACT_TIMEOUT_S=120, INDEX_TIMEOUT_S=30,
    )


class Fakes:
    """One set of fakes for one run; ``fail`` makes that stage fail technically, ``mode`` shapes a resumed result."""

    def __init__(self, db, fail: str | None = None, mode: str = "ok") -> None:
        text = "" if mode == "empty_text" else "hello world"
        script = {1: FakeOcrEngine.failed(1)} if fail == "ocr" else None
        self.engine = FakeOcrEngine(script, default_text=text)
        self.embedder = FakeEmbedder(fail_with=EmbeddingError("embed down") if fail == "indexing" else None)
        self.store = InMemoryVectorStore()
        self.indexer = Indexer(db.session_factory, self.embedder, self.store, max_chars=500)
        cls = ClassificationResult("invoice", 0.95)
        if mode == "low_confidence":
            cls = ClassificationResult("invoice", 0.1)
        elif mode == "unclassified":
            cls = ClassificationResult("unclassified", None)
        self.classifier = FakeClassifier(LlmUnavailable() if fail == "classification" else cls)
        ext = FakeExtractor()
        if fail == "extraction":
            ext = FakeExtractor(LlmUnavailable())
        elif mode == "extraction_invalid":
            ext = FakeExtractor(ExtractionOutcome('{"total": 1}', {"total": 1}, "invalid", "bad"))
        self.extractor = ext
        if fail == "validation":
            val = FakeValidator(RuntimeError("validator down"))
        elif mode == "validation_failed":
            val = FakeValidator([ValidationRuleResult("b", False, "bad")])
        else:
            val = FakeValidator()
        self.validator = val

    def calls(self) -> dict[str, int]:
        return {
            "ocr": len(self.engine.calls), "indexing": len(self.embedder.calls),
            "classification": len(self.classifier.calls), "extraction": len(self.extractor.calls),
            "validation": len(self.validator.calls),
        }


def _run(db, data_dir: Path, job_id: str, fk: Fakes) -> None:
    s = _settings(data_dir)
    deps = StageDeps(
        ocr_engine=lambda: fk.engine, classifier=lambda: fk.classifier, extractor=lambda: fk.extractor,
        validator=lambda: fk.validator, indexer=lambda: fk.indexer, vector_store=lambda: fk.store,
    )
    runner = JobRunner(db.session_factory, s, executor=make_executor(s, deps, sleep=lambda _s: None))
    try:
        runner.enqueue(job_id).result(60)
    finally:
        runner.shutdown(wait=True)


def _write_file(data_dir: Path, valid: bool) -> None:
    (data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (data_dir / "uploads" / "a.pdf").write_bytes(make_pdf_bytes(1) if valid else _GARBAGE)


def _snapshot(db, doc_id: str) -> dict:
    with db.session_factory() as s:
        doc = s.get(Document, doc_id)
        return {
            "ocr": [(r.page_number, r.status, r.extracted_text) for r in ocr_results_repo.list_by_document(s, doc_id)],
            "chunks": [(c.chunk_index, c.chunk_text) for c in document_chunks_repo.list_by_document(s, doc_id)],
            "classification": (doc.document_type, doc.classification_confidence),
            "extraction": [(r.id, r.extraction_status) for r in extraction_records_repo.list_by_document(s, doc_id)],
        }


# Stored data produced by each stage, compared before and after a Retry for every stage earlier than the failed one.
_DATA = {"ocr": ("ocr",), "indexing": ("chunks",), "classification": ("classification",), "extraction": ("extraction",)}


def _make_stuck(db, doc_id: str, job_id: str, stage: str) -> None:
    """Turn the finished failing run back into one the sweep or the watchdog must repair."""
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    with db.session_factory() as s:
        s.execute(update(Document).where(Document.id == doc_id).values(
            status="PROCESSING", failed_stage=None, last_error=None))
        s.execute(update(ProcessingJob).where(ProcessingJob.id == job_id).values(
            status="running", current_stage=stage, error_details=None, finished_at=None,
            heartbeat_at=old, deadline_at=old))
        s.commit()


def _options(failed_stage: str) -> list[str]:
    plan = list(ORDER[ORDER.index(failed_stage):])
    opts = ["ok", *(f"fail:{st_}" for st_ in plan)]
    if "ocr" in plan:
        opts.append("empty_text")
    if "classification" in plan:
        opts += ["low_confidence", "unclassified"]
    if "extraction" in plan:
        opts.append("extraction_invalid")
    if "validation" in plan:
        opts.append("validation_failed")
    return opts


# Feature: documind-ai, Property 51: Retry resumes at the failed stage and repeats no earlier stage
# **Validates: Requirements 5.6, 23.8, 23.9, 23.10, 23.11, 23.13, 14.11**
@settings(max_examples=100, deadline=None)
@given(
    failed_stage=st.sampled_from(ORDER),
    origin=st.sampled_from(("run", "sweep", "watchdog")),
    pick=st.integers(min_value=0, max_value=50),
)
def test_retry_resumes_at_failed_stage_and_repeats_no_earlier_stage(failed_stage, origin, pick):
    option = (opts := _options(failed_stage))[pick % len(opts)]
    idx = ORDER.index(failed_stage)
    plan = ORDER[idx:]
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        try:
            _write_file(data_dir, valid=failed_stage != "preprocessing")
            with db.session_factory() as s:
                d = documents_repo.create(
                    s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h",
                    mime_type="application/pdf", file_size=10, page_count=1,
                )
                first_job = job_service.create_and_enqueue(s, d.id, "preprocessing")
                s.commit()
                doc_id, first_job_id = d.id, first_job.id

            # First run: technical failure at the generated stage.
            _run(db, data_dir, first_job_id, Fakes(db, fail=failed_stage))
            if origin != "run":
                _make_stuck(db, doc_id, first_job_id, failed_stage)
                runner = JobRunner(db.session_factory, _settings(data_dir))
                try:
                    if origin == "sweep":
                        runner.startup_sweep()
                    else:
                        assert JobWatchdog(runner, _settings(data_dir)).tick() == [first_job_id]
                finally:
                    runner.shutdown(wait=True)
            with db.session_factory() as s:
                d = s.get(Document, doc_id)
                assert (d.status, d.failed_stage) == ("FAILED", failed_stage) and d.last_error
                old_error = d.last_error
            before = _snapshot(db, doc_id)

            # Retry.
            with db.session_factory() as s:
                job = retry_service.start_retry(s, doc_id)
                s.commit()
                retry_id = job.id
                assert (job.start_stage, job.status) == (failed_stage, "queued")
            with db.session_factory() as s:
                d = s.get(Document, doc_id)
                assert (d.status, d.failed_stage, d.last_error) == ("PROCESSING", None, None)
                row = s.scalars(
                    select(AuditLog).where(AuditLog.document_id == doc_id, AuditLog.new_state == "PROCESSING")
                    .order_by(AuditLog.created_at.desc())
                ).first()
                assert row.previous_state == "FAILED"
                assert row.details["cleared"] == {"failed_stage": failed_stage, "last_error": old_error}
                assert len(jobs_repo.list_by_document(s, doc_id)) == 2

            fail_stage = option.split(":")[1] if option.startswith("fail:") else None
            mode = "ok" if fail_stage else option
            _write_file(data_dir, valid=fail_stage != "preprocessing")
            fk = Fakes(db, fail=fail_stage, mode=mode)
            _run(db, data_dir, retry_id, fk)

            # No stage module earlier than failed_stage is called, and none is recorded in the job.
            calls = fk.calls()
            for earlier in ORDER[:idx]:
                assert calls.get(earlier, 0) == 0, (earlier, calls)
            after = _snapshot(db, doc_id)
            for earlier in ORDER[:idx]:
                for key in _DATA.get(earlier, ()):
                    assert after[key] == before[key], (earlier, key)
            with db.session_factory() as s:
                j = jobs_repo.get(s, retry_id)
                d = s.get(Document, doc_id)
                assert set(j.stage_progress or {}) <= set(plan)
                assert failed_stage in (j.stage_progress or {})

                if fail_stage:
                    assert (d.status, d.failed_stage, j.status) == ("FAILED", fail_stage, "failed")
                    assert d.last_error and d.review_reason is None
                    assert set(j.stage_progress) <= set(ORDER[idx:ORDER.index(fail_stage) + 1])
                elif option == "ok":
                    assert (d.status, d.review_reason, d.failed_stage, j.status) == (
                        "COMPLETED", None, None, "succeeded")
                else:  # uncertainty or a rule outcome is a result, never FAILED
                    assert (d.status, d.review_reason, d.failed_stage, d.last_error, j.status) == (
                        "NEEDS_REVIEW", option, None, None, "succeeded")

            if fail_stage:  # a further Retry is accepted and starts at the new failed stage
                with db.session_factory() as s:
                    again = retry_service.start_retry(s, doc_id)
                    s.commit()
                    assert again.start_stage == fail_stage
        finally:
            db.engine.dispose()


_STATUSES = ("PENDING", "PROCESSING", "COMPLETED", "NEEDS_REVIEW", "APPROVED", "MISSING")


# Feature: documind-ai, Property 51: Retry resumes at the failed stage and repeats no earlier stage
# **Validates: Requirements 5.6, 23.8, 23.9, 23.10, 23.11, 23.13, 14.11**
@settings(max_examples=100, deadline=None)
@given(status=st.sampled_from(_STATUSES))
def test_retry_rejects_missing_or_non_failed_document_without_change(status):
    db = new_test_db()
    try:
        svc = StatusTransitionService()
        with db.session_factory() as s:
            d = documents_repo.create(
                s, original_filename="a.pdf", file_path="u/a.pdf", file_hash="h", mime_type="application/pdf",
                file_size=1,
            )
            if status != "PENDING" and status != "MISSING":
                svc.transition(s, d.id, Status.PROCESSING, actor="api")
            if status == "COMPLETED":
                svc.transition(s, d.id, Status.COMPLETED, actor="worker")
            elif status in ("NEEDS_REVIEW", "APPROVED"):
                svc.transition(s, d.id, Status.NEEDS_REVIEW, actor="worker", review_reason="low_confidence")
                if status == "APPROVED":
                    svc.transition(s, d.id, Status.APPROVED, actor="user")
            s.commit()
            doc_id = "no-such-id" if status == "MISSING" else d.id

        def state():
            with db.session_factory() as s:
                rows = s.execute(select(Document.__table__)).mappings().all()
                return (
                    [dict(r) for r in rows], s.scalar(select(AuditLog.id).limit(1)),
                    len(s.scalars(select(AuditLog)).all()), len(s.scalars(select(ProcessingJob)).all()),
                )

        before = state()
        with db.session_factory() as s:
            if status == "MISSING":
                with pytest.raises(NotFoundError):
                    retry_service.start_retry(s, doc_id)
            else:
                with pytest.raises(ConflictError) as exc:
                    retry_service.start_retry(s, doc_id)
                assert status in str(exc.value)
            s.commit()
        assert state() == before
    finally:
        db.engine.dispose()
