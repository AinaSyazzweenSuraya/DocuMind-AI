"""Stage plan, resume_plan and the end-of-run decision with fakes (task 16.7)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.errors import ConflictError
from app.models.document import Document
from app.repositories import documents_repo, jobs_repo, ocr_results_repo
from app.services import job_service
from app.services.ai.ocr import OcrPageResult
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps, registered_stages
from app.services.status_service import Status, StatusTransitionService
from app.services.ai.classify import ClassificationResult
from tests.fixtures.fakes import FakeClassifier, FakeOcrEngine, make_pdf_bytes


def _settings(tmp_path):
    return SimpleNamespace(
        DATA_DIR=tmp_path, OCR_MAX_SIDE_PX=2600, OCR_ENGINE="paddleocr", OCR_PAGE_TIMEOUT_S=30,
        MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=600, STAGE_MAX_RETRIES=0, CONFIDENCE_THRESHOLD=0.7,
        OLLAMA_MODEL="test-model", EXTRACT_TIMEOUT_S=120,
    )


def _upload(db, tmp_path, data: bytes, pages: int | None = 2):
    (tmp_path / "uploads").mkdir(parents=True, exist_ok=True)
    (tmp_path / "uploads" / "a.pdf").write_bytes(data)
    with db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h", mime_type="application/pdf",
            file_size=len(data), page_count=pages,
        )
        job = job_service.create_and_enqueue(s, d.id, "preprocessing")
        s.commit()
        return d.id, job.id


def _run(db, tmp_path, job_id, engine):
    settings = _settings(tmp_path)
    fake = FakeClassifier(ClassificationResult("unclassified", None))
    deps = StageDeps(ocr_engine=lambda: engine, classifier=lambda: fake)
    runner = JobRunner(db.session_factory, settings, executor=make_executor(settings, deps, sleep=lambda s: None))
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown()


def _snap(db, doc_id, job_id):
    with db.session_factory() as s:
        d, j = s.get(Document, doc_id), jobs_repo.get(s, job_id)
        rows = ocr_results_repo.list_by_document(s, doc_id)
        return d, j, rows


def test_stage_modules_registered(test_db, tmp_path):
    make_executor(_settings(tmp_path), StageDeps(ocr_engine=lambda: None))
    assert {"preprocessing", "ocr"} <= set(registered_stages())


def test_upload_runs_to_needs_review_unclassified(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    eng = FakeOcrEngine(default_text="hello")
    _run(test_db, tmp_path, job_id, eng)
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.escalated) == ("NEEDS_REVIEW", "unclassified", 1)
    assert d.failed_stage is None and d.last_error is None
    assert j.status == "succeeded" and j.stage_progress["ocr"]["status"] == "succeeded"
    assert j.stage_progress["classification"]["status"] == "succeeded"
    assert [(r.page_number, r.status) for r in rows] == [(1, "completed"), (2, "completed")]
    assert len(eng.calls) == 2


def test_empty_text_gives_empty_text_reason(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    _run(test_db, tmp_path, job_id, FakeOcrEngine(default_text=""))
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, j.status) == ("NEEDS_REVIEW", "empty_text", "succeeded")


def test_total_preprocessing_failure_is_failed(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, b"%PDF-1.4 not a real pdf", pages=2)
    eng = FakeOcrEngine()
    _run(test_db, tmp_path, job_id, eng)
    d, j, rows = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "preprocessing", None)
    assert d.last_error and j.status == "failed" and eng.calls == []
    assert len(rows) == 2 and all(r.status == "failed" for r in rows)


def test_total_ocr_failure_is_failed_and_partial_continues(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    eng = FakeOcrEngine({1: FakeOcrEngine.failed(1, "boom"), 2: FakeOcrEngine.failed(2, "boom")})
    _run(test_db, tmp_path, job_id, eng)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "ocr", None) and j.status == "failed"

    doc2, job2 = _upload_second(test_db, tmp_path)
    _run(test_db, tmp_path, job2, FakeOcrEngine({1: FakeOcrEngine.failed(1, "boom")}, default_text="ok"))
    d2, j2, rows = _snap(test_db, doc2, job2)
    assert (d2.status, d2.review_reason, j2.status) == ("NEEDS_REVIEW", "unclassified", "succeeded")
    assert [r.status for r in rows] == ["failed", "completed"]


def _upload_second(db, tmp_path):
    (tmp_path / "uploads" / "b.pdf").write_bytes(make_pdf_bytes(2))
    with db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename="b.pdf", file_path="uploads/b.pdf", file_hash="h2", mime_type="application/pdf",
            file_size=10, page_count=2,
        )
        job = job_service.create_and_enqueue(s, d.id, "preprocessing")
        s.commit()
        return d.id, job.id


def test_resume_at_ocr_reuses_images_and_skips_preprocessing(test_db, tmp_path):
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(2))
    _run(test_db, tmp_path, job_id, FakeOcrEngine({1: RuntimeError("down"), 2: RuntimeError("down")}))
    images = sorted((tmp_path / "processed" / doc_id).rglob("*.png"))
    before = {p: p.stat().st_mtime_ns for p in images}
    assert images
    with test_db.session_factory() as s:
        StatusTransitionService().transition(s, doc_id, Status.PROCESSING, actor="api")
        job = job_service.create_and_enqueue(s, doc_id, "ocr")
        s.commit()
        retry_id = job.id
    _run(test_db, tmp_path, retry_id, FakeOcrEngine(default_text="again"))
    d, j, rows = _snap(test_db, doc_id, retry_id)
    assert d.status == "NEEDS_REVIEW" and j.status == "succeeded"
    assert "preprocessing" not in j.stage_progress
    assert {p: p.stat().st_mtime_ns for p in images} == before
    assert [(r.page_number, r.status, r.extracted_text) for r in rows] == [(1, "completed", "again"), (2, "completed", "again")]


@pytest.mark.parametrize(
    "stage,expected",
    [
        ("preprocessing", ["preprocessing", "ocr", "indexing", "classification", "extraction", "validation", "decide"]),
        ("ocr", ["ocr", "indexing", "classification", "extraction", "validation", "decide"]),
        ("indexing", ["indexing", "classification", "extraction", "validation", "decide"]),
        ("classification", ["classification", "extraction", "validation", "decide"]),
        ("extraction", ["extraction", "validation", "decide"]),
        ("validation", ["validation", "decide"]),
    ],
)
def test_resume_plan_suffix(stage, expected):
    assert job_service.resume_plan(stage) == expected


def test_resume_plan_rejects_unknown_stage():
    with pytest.raises(ValueError):
        job_service.resume_plan("decide")


@pytest.mark.parametrize("stage", ["preprocessing", "ocr", "indexing", "classification", "extraction", "validation"])
def test_migration_0007_accepts_every_start_stage_and_keeps_active_index(test_db, stage):
    with test_db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename="x.pdf", file_path="u/x.pdf", file_hash="hx", mime_type="application/pdf", file_size=1
        )
        job_service.create_and_enqueue(s, d.id, stage)
        s.commit()
        with pytest.raises(ConflictError):
            job_service.create_and_enqueue(s, d.id, "ocr")
        sql = s.execute(text("SELECT sql FROM sqlite_master WHERE name='ux_jobs_active'")).scalar()
        assert sql and "WHERE" in sql.upper()
