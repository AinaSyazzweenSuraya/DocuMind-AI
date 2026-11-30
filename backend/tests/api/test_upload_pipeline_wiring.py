"""Upload wired to the real pipeline executor with fakes (task 16.9; Req 21.3, 1.2, 1.8)."""
import io
import time
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models.document import Document
from app.models.ocr_result import OcrResult
from app.models.processing_job import ProcessingJob
from app.services import job_service
from alembic import command as alembic_command
from app.db.session import create_db_engine
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeOcrEngine, pipeline_stages

TERMINAL = {"NEEDS_REVIEW", "COMPLETED", "FAILED"}


def _pdf(pages=2):
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.fixture
def ctx(tmp_path):
    made = []

    def build(ocr):
        url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
        eng = create_db_engine(url, 5000)
        with eng.connect() as conn:
            alembic_command.upgrade(make_alembic_config(conn), "head")
            conn.commit()
        eng.dispose()
        settings = Settings(
            _env_file=None,
            DATABASE_URL=url,
            OLLAMA_BASE_URL="http://localhost:11434",
            OLLAMA_MODEL="m",
            EMBEDDING_MODEL="e",
            CORS_ALLOWED_ORIGINS="http://localhost:5173",
            QDRANT_LOCAL_PATH=tmp_path / "q",
            DATA_DIR=tmp_path,
            MIN_FREE_DISK_GB=0.001,
            MIN_TOTAL_RAM_GB=0.001,
        )
        app = create_app(settings, stages=pipeline_stages(ocr))
        c = TestClient(app, raise_server_exceptions=False)
        c.__enter__()
        made.append((c, app))
        return c, SimpleNamespace(session_factory=app.state.session_factory)

    yield build
    for c, app in made:
        app.state.jobs.shutdown(wait=True)
        c.__exit__(None, None, None)


def _wait_terminal(db, doc_id, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with db.session_factory() as s:
            status = s.get(Document, doc_id).status
        if status in TERMINAL:
            return status
        time.sleep(0.05)
    raise AssertionError("document did not reach a terminal status")


def test_upload_runs_real_pipeline_without_blocking(ctx):
    c, db = ctx(FakeOcrEngine(default_text="hello", delays={1: 0.8, 2: 0.8}))
    start = time.monotonic()
    r = c.post("/api/documents/upload", files={"file": ("a.pdf", _pdf())})
    elapsed = time.monotonic() - start
    assert r.status_code == 201
    assert r.json()["status"] in {"PENDING", "PROCESSING"}
    assert elapsed < 1.5  # OCR alone takes 1.6 s, so the response did not wait for it
    doc_id = r.json()["id"]

    assert _wait_terminal(db, doc_id) == "NEEDS_REVIEW"
    with db.session_factory() as s:
        assert s.query(OcrResult).filter_by(document_id=doc_id).count() == 2
        assert [j.status for j in s.query(ProcessingJob).filter_by(document_id=doc_id)] == ["succeeded"]


def test_failed_enqueue_leaves_no_file_and_no_row(ctx, tmp_path, monkeypatch):
    c, db = ctx(FakeOcrEngine())

    def boom(*a, **k):
        raise RuntimeError("enqueue down")

    monkeypatch.setattr(job_service, "create_and_enqueue", boom)
    r = c.post("/api/documents/upload", files={"file": ("a.pdf", _pdf())})
    assert r.status_code >= 400
    with db.session_factory() as s:
        assert s.query(Document).count() == 0 and s.query(ProcessingJob).count() == 0
    stored = [p for p in tmp_path.rglob("*") if p.is_file() and not p.name.startswith("t.db") and p.relative_to(tmp_path).parts[0] != "q"]
    assert stored == []
