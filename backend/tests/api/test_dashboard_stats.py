"""GET /api/dashboard/stats (task 17.8)."""
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models.document import Document
from tests.fixtures.db import new_test_db

STATUSES = ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"]
TYPES = ["invoice", "receipt", "contract", "unclassified", "none"]


def _client(tmp_path, db, **extra):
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
            **extra,
        )
    )
    c = TestClient(app)
    c.__enter__()
    app.state.session_factory = db.session_factory
    return c


def _add(db, n, status, dtype):
    extra = {}
    if status == "FAILED":
        extra = {"failed_stage": "ocr", "last_error": "boom"}
    if status == "NEEDS_REVIEW":
        extra = {"review_reason": "low_confidence"}
    with db.session_factory() as s:
        s.add(Document(id=f"d{n}", original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
                       mime_type="application/pdf", file_size=1, status=status, document_type=dtype, **extra))
        s.commit()


def test_empty_database_gives_all_zeros(tmp_path):
    db = new_test_db()
    c = _client(tmp_path, db)
    try:
        r = c.get("/api/dashboard/stats")
    finally:
        c.__exit__(None, None, None)
    assert r.status_code == 200
    assert r.json() == {
        "by_status": {s: 0 for s in STATUSES},
        "by_type": {t: 0 for t in TYPES},
        "awaiting_review": 0,
    }


def test_mixed_data_is_tallied(tmp_path):
    db = new_test_db()
    rows = [
        ("PENDING", None), ("PENDING", None), ("COMPLETED", "invoice"), ("FAILED", None),
        ("NEEDS_REVIEW", "unclassified"), ("NEEDS_REVIEW", "receipt"), ("APPROVED", "invoice"),
    ]
    for n, (st, ty) in enumerate(rows):
        _add(db, n, st, ty)
    c = _client(tmp_path, db)
    try:
        body = c.get("/api/dashboard/stats").json()
    finally:
        c.__exit__(None, None, None)
    assert body["by_status"] == {
        "PENDING": 2, "PROCESSING": 0, "COMPLETED": 1, "FAILED": 1, "NEEDS_REVIEW": 2, "APPROVED": 1,
    }
    assert body["by_type"] == {"invoice": 2, "receipt": 1, "contract": 0, "unclassified": 1, "none": 3}
    assert body["awaiting_review"] == 2


def test_requires_token_when_configured(tmp_path):
    db = new_test_db()
    c = _client(tmp_path, db, API_AUTH_TOKEN="s3cret-token-value")
    try:
        assert c.get("/api/dashboard/stats").status_code == 401
        ok = c.get("/api/dashboard/stats", headers={"Authorization": "Bearer s3cret-token-value"})
    finally:
        c.__exit__(None, None, None)
    assert ok.status_code == 200
