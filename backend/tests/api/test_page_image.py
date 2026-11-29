"""GET /api/documents/{id}/pages/{page}/image (task 17.10)."""
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.api.test_documents_upload import FakeJobs, _pdf
from tests.fixtures.db import new_test_db

TOKEN = "s3cret-token-value"
DISPLAY = b"\x89PNG-display"
OCR = b"\x89PNG-ocr"


@pytest.fixture
def ctx(tmp_path):
    clients = []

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
        clients.append(c)
        app.state.session_factory = db.session_factory
        app.state.jobs = FakeJobs()
        return c

    yield build
    for c in clients:
        c.__exit__(None, None, None)


def _doc(c, tmp_path, headers=None):
    r = c.post("/api/documents/upload", files={"file": ("a.pdf", _pdf(pages=2))}, headers=headers)
    assert r.status_code == 201
    doc_id = r.json()["id"]
    d = tmp_path / "processed" / doc_id
    d.mkdir(parents=True)
    (d / "1_display.png").write_bytes(DISPLAY)
    (d / "1_ocr.png").write_bytes(OCR)  # page 2 failed preprocessing: no files
    return doc_id


def test_variants_and_defaults(ctx, tmp_path):
    c = ctx()
    i = _doc(c, tmp_path)
    base = f"/api/documents/{i}/pages/1/image"
    for url, body in [(base, DISPLAY), (base + "?variant=display", DISPLAY), (base + "?variant=ocr", OCR)]:
        r = c.get(url)
        assert r.status_code == 200 and r.content == body
        assert r.headers["content-type"] == "image/png"


def test_invalid_variant_names_field(ctx, tmp_path):
    c = ctx()
    i = _doc(c, tmp_path)
    r = c.get(f"/api/documents/{i}/pages/1/image?variant=other")
    assert r.status_code == 422
    assert "variant" in r.text


@pytest.mark.parametrize("page", [0, 3, 2])
def test_missing_pages_404(ctx, tmp_path, page):
    c = ctx()
    i = _doc(c, tmp_path)
    assert c.get(f"/api/documents/{i}/pages/{page}/image").status_code == 404


def test_unknown_document_and_escape_404(ctx, tmp_path):
    c = ctx()
    _doc(c, tmp_path)
    (tmp_path / "secret_1_ocr.png").write_bytes(b"secret")
    assert c.get("/api/documents/nope/pages/1/image").status_code == 404
    for bad in ["..", "%2e%2e", "..%2f..", "a%2f..%2f..", "%5c..", "..%5c.."]:
        r = c.get(f"/api/documents/{bad}/pages/1/image")
        assert r.status_code == 404 and b"secret" not in r.content


def test_requires_token(ctx, tmp_path):
    c = ctx(API_AUTH_TOKEN=TOKEN)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    i = _doc(c, tmp_path, headers=auth)
    url = f"/api/documents/{i}/pages/1/image"
    assert c.get(url).status_code == 401
    assert c.get(url, headers=auth).status_code == 200
