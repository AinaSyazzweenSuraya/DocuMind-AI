"""Property 29: upload response time is independent of pipeline processing time (task 16.13)."""
import io
import itertools
import threading
import time
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeOcrEngine, pipeline_stages

pytestmark = pytest.mark.property

TERMINAL = {"NEEDS_REVIEW", "COMPLETED", "FAILED"}
_counter = itertools.count(1)


class GatedOcr(FakeOcrEngine):
    """OCR that cannot finish until the test releases it, so the upload response
    provably returned while the pipeline was still running."""

    def __init__(self):
        super().__init__()
        self.gate = threading.Event()

    def extract_text(self, image_path, page_number, timeout_s):
        self.gate.wait(10)
        return super().extract_text(image_path, page_number, timeout_s)


def _pdf(pages, size):
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(size, size)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("p29")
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
    ocr = GatedOcr()
    app = create_app(settings, stages=pipeline_stages(ocr))
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    yield client, app, ocr
    ocr.gate.set()
    app.state.jobs.shutdown(wait=True)
    client.__exit__(None, None, None)


def _wait_terminal(app, doc_id, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with app.state.session_factory() as s:
            status = s.get(Document, doc_id).status
        if status in TERMINAL:
            return status
        time.sleep(0.005)
    raise AssertionError("document did not reach a terminal status")


# Feature: documind-ai, Property 29: Upload response time is independent of pipeline processing time
# **Validates: Requirements 21.3, 1.2**
@settings(max_examples=100, deadline=None)
@given(pages=st.integers(1, 3), page_delays=st.lists(st.floats(0, 0.05), min_size=3, max_size=3))
def test_upload_response_independent_of_pipeline_time(env, pages, page_delays):
    client, app, ocr = env
    ocr.gate.clear()
    ocr.delays = {i + 1: d for i, d in enumerate(page_delays)}
    pdf = _pdf(pages, 100 + next(_counter))  # unique content per example

    r = client.post("/api/documents/upload", files={"file": ("a.pdf", pdf)})
    # The pipeline is blocked on the gate, so a 201 means the response did not wait for it.
    assert r.status_code == 201
    assert r.json()["status"] in {"PENDING", "PROCESSING"}
    doc_id = r.json()["id"]
    with app.state.session_factory() as s:
        assert s.get(Document, doc_id).status in {"PENDING", "PROCESSING"}

    ocr.gate.set()
    assert _wait_terminal(app, doc_id) in TERMINAL
