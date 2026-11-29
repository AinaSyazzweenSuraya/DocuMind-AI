"""Property 25: dashboard counts are a correct, complete tally (task 17.9)."""
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from app.config import Settings
from app.main import create_app
from app.models.document import DOCUMENT_TYPES, STATUSES, Document
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

_docs = st.lists(
    st.tuples(st.sampled_from(STATUSES), st.sampled_from((None, *DOCUMENT_TYPES))),
    max_size=40,
)


# Feature: documind-ai, Property 25: Dashboard counts are a correct, complete tally
# **Validates: Requirements 12.4, 12.7**
@settings(max_examples=100, deadline=None)
@given(docs=_docs)
def test_dashboard_counts_are_a_correct_complete_tally(docs):
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with db.session_factory() as s:
            for i, (status, dtype) in enumerate(docs):
                extra = {}
                if status == "FAILED":
                    extra = {"failed_stage": "ocr", "last_error": "boom"}
                elif status == "NEEDS_REVIEW":
                    extra = {"review_reason": "low_confidence"}
                s.add(Document(id=f"d{i}", original_filename=f"f{i}.pdf", file_path=f"u/{i}.pdf",
                               file_hash=f"h{i}", mime_type="application/pdf", file_size=1,
                               status=status, document_type=dtype, **extra))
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
            body = client.get("/api/dashboard/stats").json()

    status_tally = Counter(s for s, _ in docs)
    type_tally = Counter("none" if t is None else t for _, t in docs)

    assert body["by_status"] == {s: status_tally.get(s, 0) for s in STATUSES}
    assert body["by_type"] == {t: type_tally.get(t, 0) for t in (*DOCUMENT_TYPES, "none")}
    assert sum(body["by_status"].values()) == len(docs)
    assert sum(body["by_type"].values()) == len(docs)
    assert body["awaiting_review"] == status_tally.get("NEEDS_REVIEW", 0)
