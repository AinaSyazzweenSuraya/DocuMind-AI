"""POST /api/documents/upload (task 15.6)."""
import io

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models.processing_job import ProcessingJob
from tests.fixtures.db import new_test_db

TOKEN = "s3cret-token-value"


class FakeJobs:
    def __init__(self):
        self.enqueued = []

    def enqueue(self, job_id):
        self.enqueued.append(job_id)


def _pdf(pages=1, tag=0):
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200 + tag, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _png(tag=0):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8 + tag, 8)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def ctx(tmp_path):
    made = []

    def build(**extra):
        db = new_test_db()
        app = create_app(
            Settings(
                _env_file=None,
                DATABASE_URL="sqlite:///:memory:",
                OLLAMA_BASE_URL="http://localhost:11434",
                OLLAMA_MODEL="m",
                EMBEDDING_MODEL="e",
                CORS_ALLOWED_ORIGINS="http://localhost:5173",
                QDRANT_LOCAL_PATH=tmp_path / "q",
                DATA_DIR=tmp_path,
                **{"MIN_FREE_DISK_GB": 0.001, "MIN_TOTAL_RAM_GB": 0.001, **extra},
            )
        )
        c = TestClient(app)
        c.__enter__()
        made.append(c)
        app.state.session_factory = db.session_factory
        app.state.jobs = FakeJobs()
        return c, db, app.state.jobs

    yield build
    for c in made:
        c.__exit__(None, None, None)


def _post(c, data, name="a.pdf", headers=None):
    return c.post("/api/documents/upload", files={"file": (name, data)}, headers=headers)


def test_created_then_duplicate(ctx):
    c, db, jobs = ctx()
    data = _pdf()
    r = _post(c, data)
    assert r.status_code == 201
    body = r.json()
    assert body["duplicate"] is False and body["status"] == "PENDING" and body["page_count"] == 1
    assert body["mime_type"] == "application/pdf" and body["index_status"] == "not_indexed"
    assert "file_path" not in body and "file_hash" not in body
    with db.session_factory() as s:
        queued = s.query(ProcessingJob).all()
    assert [j.status for j in queued] == ["queued"] and jobs.enqueued == [queued[0].id]

    r2 = _post(c, data, name="again.pdf")
    assert r2.status_code == 200
    assert r2.json()["duplicate"] is True and r2.json()["id"] == body["id"]
    assert len(jobs.enqueued) == 1


def test_image_upload(ctx):
    c, _, _ = ctx()
    r = _post(c, _png(), name="x.png")
    assert r.status_code == 201 and r.json()["mime_type"] == "image/png"


@pytest.mark.parametrize(
    "name,data,status,code",
    [
        ("a.txt", b"hello", 400, "UNSUPPORTED_FILE_TYPE"),
        ("a.pdf", b"", 400, "EMPTY_FILE"),
        ("a.pdf", b"not a pdf at all", 400, "UNSUPPORTED_FILE_TYPE"),
    ],
)
def test_validation_errors(ctx, name, data, status, code):
    c, _, jobs = ctx()
    r = _post(c, data, name=name)
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert jobs.enqueued == []


def test_missing_file_is_empty_file(ctx):
    c, _, _ = ctx()
    r = c.post("/api/documents/upload")
    assert r.status_code == 400 and r.json()["error"]["code"] == "EMPTY_FILE"


def test_too_large(ctx):
    c, _, _ = ctx(MAX_UPLOAD_MB=1)
    r = _post(c, _pdf() + b"0" * (1024 * 1024 + 1))
    assert r.status_code == 413 and r.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_too_many_pages(ctx):
    c, _, _ = ctx(MAX_PDF_PAGES=2)
    r = _post(c, _pdf(pages=3))
    assert r.status_code == 422 and r.json()["error"]["code"] == "PDF_TOO_MANY_PAGES"


def test_queue_full(ctx):
    c, _, _ = ctx(MAX_QUEUED_JOBS=1)
    assert _post(c, _pdf(tag=1)).status_code == 201
    r = _post(c, _pdf(tag=2))
    assert r.status_code == 429 and r.json()["error"]["code"] == "QUEUE_FULL"


def test_insufficient_resources(ctx):
    c, _, jobs = ctx(MIN_FREE_DISK_GB=100000)
    r = _post(c, _pdf())
    assert r.status_code == 503 and r.json()["error"]["code"] == "INSUFFICIENT_RESOURCES"
    assert jobs.enqueued == []


def test_requires_token_when_configured(ctx):
    c, _, _ = ctx(API_AUTH_TOKEN=TOKEN)
    assert _post(c, _pdf()).status_code == 401
    ok = _post(c, _pdf(), headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 201
