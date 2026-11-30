"""First-milestone end-to-end test with fakes (task 26.2; Req 4.6, 4.7, 13.1, 21.3, 20.1).

Upload -> preprocessing -> OCR (fake engine) -> polling leaves PENDING -> OCR results in page order
-> page image -> restart on the same database file -> health reports Ollama available (fake client).
Classification/extraction stages are not exercised here (tasks 23.2 / 24.x).
"""
import io
import time
from types import SimpleNamespace

import pypdfium2 as pdfium
from alembic import command as alembic_command
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeOcrEngine, FakeOllamaClient, pipeline_stages

TERMINAL = {"NEEDS_REVIEW", "COMPLETED", "FAILED"}


def _pdf(pages=3):
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _app(tmp_path, url, ocr, ollama):
    settings = Settings(
        _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
    )
    app = create_app(settings, stages=pipeline_stages(ocr))
    app.state.ollama_client = ollama  # health probe uses the fake
    return app


def _poll(c, doc_id, timeout=20.0):
    end = time.monotonic() + timeout
    seen = []
    while time.monotonic() < end:
        body = c.get(f"/api/documents/{doc_id}").json()
        seen.append(body["status"])
        if body["status"] in TERMINAL and all(j["status"] in ("succeeded", "failed") for j in body["jobs"]):
            return body, seen
        time.sleep(0.05)
    raise AssertionError(f"document did not finish: {seen[-3:]}")


def _assert_results(c, doc_id):
    body = c.get(f"/api/documents/{doc_id}").json()
    assert [r["page_number"] for r in body["ocr_results"]] == [1, 2, 3]
    assert [r["text"] for r in body["ocr_results"]] == ["text page 1", "text page 2", "text page 3"]
    assert all(r["status"] == "completed" for r in body["ocr_results"])
    return body


def test_first_milestone_end_to_end_with_restart(tmp_path):
    url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    eng = create_db_engine(url, 5000)
    with eng.connect() as conn:
        alembic_command.upgrade(make_alembic_config(conn), "head")
        conn.commit()
    eng.dispose()

    # Pages 1 and 3 answer slower than page 2 so a wrong ordering would show up.
    ocr = FakeOcrEngine(
        {1: "text page 1", 2: "text page 2", 3: "text page 3"}, delays={1: 0.3, 3: 0.1}
    )
    app = _app(tmp_path, url, ocr, FakeOllamaClient(healthy=True))
    with TestClient(app, raise_server_exceptions=False) as c:
        try:
            r = c.post("/api/documents/upload", files={"file": ("a.pdf", _pdf())})
            assert r.status_code == 201
            doc_id = r.json()["id"]

            body, seen = _poll(c, doc_id)  # leaves PENDING, reaches a terminal status
            assert seen[-1] == "NEEDS_REVIEW"
            assert "PENDING" not in seen[-1:]
            _assert_results(c, doc_id)

            img = c.get(f"/api/documents/{doc_id}/pages/1/image")
            assert img.status_code == 200
            assert img.headers["content-type"].startswith("image/")
            assert len(img.content) > 0

            h = c.get("/api/health")
            assert h.status_code == 200
            assert h.json()["services"]["ollama"] == "available"
            assert h.json()["services"]["database"] == "available"
        finally:
            app.state.jobs.shutdown(wait=True)

    # Restart: a new app on the same database file and data dir.
    app2 = _app(tmp_path, url, FakeOcrEngine(), FakeOllamaClient(healthy=True))
    with TestClient(app2, raise_server_exceptions=False) as c2:
        try:
            again = _assert_results(c2, doc_id)
            assert again["status"] == "NEEDS_REVIEW"
            assert [d["id"] for d in c2.get("/api/documents").json()] == [doc_id]
            assert c2.get(f"/api/documents/{doc_id}/pages/1/image").status_code == 200
            assert c2.get("/api/health").json()["services"]["ollama"] == "available"
        finally:
            app2.state.jobs.shutdown(wait=True)
