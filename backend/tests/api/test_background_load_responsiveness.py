"""API stays responsive while slow fake stages run (task 16.15; Req 21.2, 21.6)."""
import io
import time
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeOcrEngine, FakeOllamaClient, pipeline_stages

TERMINAL = {"NEEDS_REVIEW", "COMPLETED", "FAILED"}
HEALTH_P95_S = 1.0
LIST_P95_S = 3.0
SAMPLES = 20


def _pdf(pages=3):
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _p95(values):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


@pytest.fixture
def client(tmp_path):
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
    ocr = FakeOcrEngine(default_text="hello", delays={1: 1.5, 2: 1.5, 3: 1.5})
    app = create_app(settings, stages=pipeline_stages(ocr))
    app.state.ollama_client = FakeOllamaClient()  # health probe never reaches a real Ollama
    c = TestClient(app, raise_server_exceptions=False)
    c.__enter__()
    yield c, app
    app.state.jobs.shutdown(wait=True)
    c.__exit__(None, None, None)


def test_health_and_list_stay_responsive_during_background_processing(client):
    c, app = client
    ids = []
    for i in range(2):
        r = c.post("/api/documents/upload", files={"file": (f"a{i}.pdf", _pdf())})
        assert r.status_code == 201
        ids.append(r.json()["id"])

    health, listing = [], []
    in_flight = 0
    for _ in range(SAMPLES):
        with app.state.session_factory() as s:
            if any(s.get(Document, d).status not in TERMINAL for d in ids):
                in_flight += 1
        t = time.monotonic()
        assert c.get("/api/health").status_code == 200
        health.append(time.monotonic() - t)
        t = time.monotonic()
        assert c.get("/api/documents").status_code == 200
        listing.append(time.monotonic() - t)
        time.sleep(0.05)

    assert in_flight >= SAMPLES // 2, "background work should overlap the measurements"
    assert _p95(health) < HEALTH_P95_S
    assert _p95(listing) < LIST_P95_S
