"""POST /api/documents/{id}/ocr and the job endpoints (task 16.10; design 12.3)."""
import io
import time
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeOcrEngine, pipeline_stages

TERMINAL = {"NEEDS_REVIEW", "COMPLETED", "FAILED"}


def _pdf():
    pdf = pdfium.PdfDocument.new()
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
            _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
            EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
            DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
        )
        app = create_app(settings, stages=pipeline_stages(ocr))
        c = TestClient(app, raise_server_exceptions=False)
        c.__enter__()
        made.append((c, app))
        return c, app.state.session_factory

    yield build
    for c, app in made:
        app.state.jobs.shutdown(wait=True)
        c.__exit__(None, None, None)


def _wait_terminal(factory, doc_id, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with factory() as s:
            st = s.get(Document, doc_id).status
            busy = s.query(ProcessingJob).filter(ProcessingJob.status.in_(["queued", "running"])).count()
        if st in TERMINAL and not busy:
            return st
        time.sleep(0.05)
    raise AssertionError("pipeline did not finish")


def _uploaded(c, factory):
    r = c.post("/api/documents/upload", files={"file": ("a.pdf", _pdf())})
    assert r.status_code == 201
    doc_id = r.json()["id"]
    _wait_terminal(factory, doc_id)
    return doc_id


def _set_status(factory, doc_id, status):
    with factory() as s:
        s.execute(text("UPDATE documents SET status=:s WHERE id=:i"), {"s": status, "i": doc_id})
        s.commit()


def test_ocr_returns_202_without_waiting_and_document_is_processing(ctx):
    ocr = FakeOcrEngine(default_text="hi")
    c, factory = ctx(ocr)
    doc_id = _uploaded(c, factory)
    ocr.delays = {1: 1.5}
    start = time.monotonic()
    r = c.post(f"/api/documents/{doc_id}/ocr")
    assert time.monotonic() - start < 1.0
    assert r.status_code == 202
    body = r.json()
    assert set(body) == {"job_id", "status", "job_status"}
    assert body["status"] == "PROCESSING" and body["job_status"] == "queued"
    assert c.get(f"/api/documents/{doc_id}/jobs").json()[0]["job_id"] == body["job_id"]
    assert c.get(f"/api/jobs/{body['job_id']}").json()["document_id"] == doc_id
    with factory() as s:
        assert s.get(Document, doc_id).status == "PROCESSING"
        assert s.query(AuditLog).filter_by(document_id=doc_id, new_state="PROCESSING").count() >= 1


def test_ocr_404_for_unknown_document(ctx):
    c, _ = ctx(FakeOcrEngine())
    assert c.post("/api/documents/nope/ocr").status_code == 404
    assert c.get("/api/documents/nope/jobs").status_code == 404
    assert c.get("/api/jobs/nope").status_code == 404


def test_ocr_409_names_status_for_processing_document_and_creates_no_job(ctx):
    c, factory = ctx(FakeOcrEngine())
    doc_id = _uploaded(c, factory)
    _set_status(factory, doc_id, "PROCESSING")
    with factory() as s:
        before = s.query(ProcessingJob).count()
    r = c.post(f"/api/documents/{doc_id}/ocr")
    assert r.status_code == 409 and "PROCESSING" in r.text
    with factory() as s:
        assert s.query(ProcessingJob).count() == before
        assert s.get(Document, doc_id).status == "PROCESSING"


def test_ocr_409_for_active_job_leaves_no_change(ctx):
    c, factory = ctx(FakeOcrEngine())
    doc_id = _uploaded(c, factory)
    _set_status(factory, doc_id, "PENDING")
    with factory() as s:
        s.add(ProcessingJob(id="active-1", document_id=doc_id, start_stage="preprocessing", status="running"))
        s.commit()
        before = s.query(ProcessingJob).count()
    r = c.post(f"/api/documents/{doc_id}/ocr")
    assert r.status_code == 409
    with factory() as s:
        assert s.query(ProcessingJob).count() == before
        assert s.get(Document, doc_id).status == "PENDING"


def test_jobs_list_is_newest_first(ctx):
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    ids = []
    for _ in range(2):
        r = c.post(f"/api/documents/{doc_id}/ocr")
        assert r.status_code == 202
        ids.append(r.json()["job_id"])
        _wait_terminal(factory, doc_id)
    listed = [j["job_id"] for j in c.get(f"/api/documents/{doc_id}/jobs").json()]
    assert listed[:2] == [ids[1], ids[0]] and len(listed) == 3
