"""Property 57: A full queue rejects uploads with HTTP 429 and stores nothing (Req 1.12, 23.7, 24.1)."""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import Settings
from app.core.errors import QueueFullError
from app.main import create_app
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from app.services import job_service
from app.services.resource_gate import check_queue
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import make_pdf_bytes

pytestmark = pytest.mark.property


def _files(data_dir: Path) -> set[str]:
    return {
        str(p.relative_to(data_dir))
        for p in data_dir.rglob("*")
        if p.is_file() and p.relative_to(data_dir).parts[0] != "q"
    }


# Feature: documind-ai, Property 57: A full queue rejects uploads with HTTP 429 and stores nothing
# **Validates: Requirements 1.12, 23.7, 24.1**
@settings(max_examples=100, deadline=None)
@given(limit=st.integers(1, 3), attempts=st.integers(1, 6), pages=st.integers(1, 3))
def test_upload_rejected_with_429_iff_queue_reached_limit(limit, attempts, pages):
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
                    MAX_QUEUED_JOBS=limit,
                    MIN_FREE_DISK_GB=0.001,
                    MIN_TOTAL_RAM_GB=0.001,
                )
            )
            with TestClient(app) as client:
                app.state.session_factory = db.session_factory
                app.state.jobs = SimpleNamespace(enqueue=lambda job_id: None)
                for i in range(attempts):
                    with db.session_factory() as s:
                        queued = job_service.queued_count(s)
                        docs = s.query(Document).count()
                        jobs = s.query(ProcessingJob).count()
                    files = _files(data_dir)
                    # distinct content per attempt so none is a duplicate
                    data = make_pdf_bytes(pages) + b"\n%" + str(i).encode()
                    r = client.post("/api/documents/upload", files={"file": (f"d{i}.pdf", data)})
                    with db.session_factory() as s:
                        docs_after = s.query(Document).count()
                        jobs_after = s.query(ProcessingJob).count()
                    if queued >= limit:
                        assert r.status_code == 429, r.text
                        err = r.json()["error"]
                        assert err["code"] == "QUEUE_FULL"
                        assert str(limit) in err["message"]
                        assert (docs_after, jobs_after) == (docs, jobs)
                        assert _files(data_dir) == files
                    else:
                        assert r.status_code == 201, r.text
                        assert (docs_after, jobs_after) == (docs + 1, jobs + 1)
    finally:
        db.engine.dispose()


# Feature: documind-ai, Property 57: A full queue rejects uploads with HTTP 429 and stores nothing
# **Validates: Requirements 1.12, 23.7, 24.1**
@settings(max_examples=100, deadline=None)
@given(limit=st.integers(1, 50), queued=st.integers(0, 120))
def test_queue_gate_boundary(limit, queued):
    if queued >= limit:
        with pytest.raises(QueueFullError) as ei:
            check_queue(limit, queued_count=lambda: queued)
        assert str(limit) in ei.value.message
    else:
        check_queue(limit, queued_count=lambda: queued)
