"""Property 3: document listing is sorted and reflects existence (task 17.2)."""
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from app.config import Settings
from app.main import create_app
from app.models.document import Document
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

_BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)

# Minute offsets may repeat so that timestamp ties are exercised.
_offsets = st.lists(st.integers(0, 50), max_size=8)


# Feature: documind-ai, Property 3: Document listing is always sorted and reflects existence
# **Validates: Requirements 2.1, 2.2, 2.5**
@settings(max_examples=100, deadline=None)
@given(offsets=_offsets)
def test_listing_sorted_and_reflects_existence(offsets):
    db = new_test_db()
    ids = [f"doc{i}" for i in range(len(offsets))]
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with db.session_factory() as s:
            for d, m in zip(ids, offsets):
                s.add(Document(id=d, original_filename=f"{d}.pdf", file_path=f"u/{d}.pdf", file_hash=f"h{d}",
                               mime_type="application/pdf", file_size=1,
                               uploaded_at=_BASE + timedelta(minutes=m)))
            s.commit()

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
            )
        )
        with TestClient(app) as client:
            app.state.session_factory = db.session_factory
            listing = client.get("/api/documents")
            found = [client.get(f"/api/documents/{d}") for d in ids]
            missing = client.get("/api/documents/does-not-exist")

    assert listing.status_code == 200
    body = listing.json()
    assert sorted(x["id"] for x in body) == sorted(ids)
    stamps = [datetime.fromisoformat(x["uploaded_at"].replace("Z", "+00:00")) for x in body]
    assert stamps == sorted(stamps, reverse=True)
    assert all(r.status_code == 200 for r in found)
    assert [r.json()["id"] for r in found] == ids
    assert missing.status_code == 404
