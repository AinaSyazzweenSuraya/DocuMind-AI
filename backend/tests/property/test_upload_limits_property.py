"""Property 40: Upload limits and PDF integrity are enforced before any storage (Req 1.4, 1.9, 1.10, 22.8)."""
import io
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.models.document import Document
from app.services.upload_service import validate_upload
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FIXTURES_DIR, make_pdf_bytes

pytestmark = pytest.mark.property

MB = 1024 * 1024
ENCRYPTED = (FIXTURES_DIR / "encrypted_user_password.pdf").read_bytes()
OWNER_ONLY = (FIXTURES_DIR / "owner_password_only.pdf").read_bytes()

# (size mode, pdf state, max pages, page count, max upload MB)
scenarios = st.tuples(
    st.sampled_from(["small", "under", "exact", "over"]),
    st.sampled_from(["valid", "owner_only", "encrypted", "corrupt"]),
    st.integers(1, 4),
    st.integers(1, 6),
    st.just(1),
)


def _build(size_mode, state, max_pages, pages):
    """Return (bytes, expected error code or None, page count found)."""
    if state == "valid":
        data = make_pdf_bytes(pages)
    elif state == "owner_only":
        data = OWNER_ONLY
    elif state == "encrypted":
        data = ENCRYPTED
    else:
        data = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog " + b"\x00\xff garbage"
    target = {"small": None, "under": MB - 1, "exact": MB, "over": MB + 1}[size_mode]
    if target is not None:
        data = data + b"\n" * (target - len(data))
    if len(data) > MB:
        return data, "FILE_TOO_LARGE", None
    if state == "encrypted":
        return data, "PDF_ENCRYPTED", None
    if state == "corrupt":
        return data, "PDF_CORRUPT", None
    if state == "owner_only":
        pages = 3  # page count of the owner_password_only.pdf fixture
    found = pages
    if pages > max_pages:
        return data, "PDF_TOO_MANY_PAGES", found
    return data, None, found


def _no_leftovers(data_dir: Path) -> None:
    assert [p for p in data_dir.rglob("*") if p.is_file()] == []


class _Endless:
    """Binary stream that never ends and records how many bytes were requested/served."""

    def __init__(self):
        self.served = 0

    def read(self, n=-1):
        if n is None or n < 0:
            raise AssertionError("unbounded read")
        self.served += n
        return b"%PDF" + b"x" * (n - 4) if self.served == n and n >= 4 else b"x" * n


# Feature: documind-ai, Property 40: Upload limits and PDF integrity are enforced before any storage
# **Validates: Requirements 1.4, 1.9, 1.10, 22.8**
@settings(max_examples=100, deadline=None)
@given(sc=scenarios)
def test_validate_upload_enforces_limits_and_leaves_nothing(sc):
    size_mode, state, max_pages, pages, max_mb = sc
    data, expected, found = _build(size_mode, state, max_pages, pages)
    with tempfile.TemporaryDirectory() as td:
        data_dir = Path(td).resolve()
        cfg = SimpleNamespace(DATA_DIR=data_dir, MAX_UPLOAD_MB=max_mb, MAX_PDF_PAGES=max_pages)
        try:
            validated = validate_upload(io.BytesIO(data), "doc.pdf", cfg)
        except AppError as exc:
            assert expected == exc.code, (expected, exc.code)
            if expected == "FILE_TOO_LARGE":
                assert f"{max_mb} MB" in exc.message
            if expected == "PDF_TOO_MANY_PAGES":
                assert str(found) in exc.message and str(max_pages) in exc.message
            _no_leftovers(data_dir)  # no temp file, nothing stored
        else:
            assert expected is None
            assert validated.size == len(data)
            assert validated.path.is_file()
            assert not (data_dir / "uploads").exists()  # validation alone stores nothing


# Feature: documind-ai, Property 40: Upload limits and PDF integrity are enforced before any storage
# **Validates: Requirements 1.4, 1.9, 1.10, 22.8**
@settings(max_examples=100, deadline=None)
@given(extra=st.integers(0, 3 * 1024 * 1024), max_mb=st.just(1))
def test_size_check_stops_reading_at_the_limit(extra, max_mb):
    with tempfile.TemporaryDirectory() as td:
        data_dir = Path(td).resolve()
        cfg = SimpleNamespace(DATA_DIR=data_dir, MAX_UPLOAD_MB=max_mb, MAX_PDF_PAGES=5)
        stream = _Endless()
        with pytest.raises(AppError) as ei:
            validate_upload(stream, "doc.pdf", cfg)
        assert ei.value.code == "FILE_TOO_LARGE"
        assert stream.served <= max_mb * MB + 1  # never buffers beyond limit + 1 byte
        _no_leftovers(data_dir)


# Feature: documind-ai, Property 40: Upload limits and PDF integrity are enforced before any storage
# **Validates: Requirements 1.4, 1.9, 1.10, 22.8**
@settings(max_examples=100, deadline=None)
@given(sc=scenarios)
def test_upload_route_rejections_leave_no_file_or_row(sc):
    size_mode, state, max_pages, pages, max_mb = sc
    data, expected, _ = _build(size_mode, state, max_pages, pages)
    db = new_test_db()
    try:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td).resolve()
            app = create_app(
                Settings(
                    _env_file=None,
                    DATABASE_URL="sqlite:///:memory:",
                    OLLAMA_BASE_URL="http://localhost:11434",
                    OLLAMA_MODEL="m",
                    EMBEDDING_MODEL="e",
                    CORS_ALLOWED_ORIGINS="http://localhost:5173",
                    QDRANT_LOCAL_PATH=data_dir / "q",
                    DATA_DIR=data_dir,
                    MAX_UPLOAD_MB=max_mb,
                    MAX_PDF_PAGES=max_pages,
                    MIN_FREE_DISK_GB=0.001,
                    MIN_TOTAL_RAM_GB=0.001,
                )
            )
            with TestClient(app) as client:
                app.state.session_factory = db.session_factory
                app.state.jobs = SimpleNamespace(enqueue=lambda job_id: None)
                r = client.post("/api/documents/upload", files={"file": ("doc.pdf", data)})
            with db.session_factory() as s:
                rows = s.query(Document).count()
            files = [p for p in data_dir.rglob("*") if p.is_file() and "q" not in p.relative_to(data_dir).parts[:1]]
            if expected is None:
                assert r.status_code == 201 and rows == 1
            else:
                assert r.status_code in (413, 422)
                assert r.json()["error"]["code"] == expected
                assert rows == 0
                assert files == [], files
    finally:
        db.engine.dispose()
