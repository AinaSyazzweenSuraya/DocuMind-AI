"""Property 45: trigger endpoints answer 202 immediately and create exactly one job (Req 4.8, 4.9, 6.1, 23.1, 23.8).

Also the endpoint half of Property 41: no job (and no audit row) when PROCESSING is not a permitted target.
The JobRunner is replaced by a recording fake, so no stage ever runs.
"""
import atexit
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import Settings
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

ALL_STATUSES = ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"]
PROCESSING_PERMITTED = ["PENDING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"]
# (endpoint, statuses that are eligible). /retry only accepts FAILED documents.
ELIGIBLE = {"ocr": PROCESSING_PERMITTED, "extract": PROCESSING_PERMITTED, "retry": ["FAILED"]}
STAGES = ["preprocessing", "ocr", "indexing", "classification", "extraction", "validation"]
REASONS = ["low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed"]

_env = {}


def _ctx():
    """One app + database for the module; each example inserts its own fresh document."""
    if not _env:
        tmp = tempfile.TemporaryDirectory()
        data_dir = Path(tmp.name).resolve()
        db = new_test_db()
        app = create_app(
            Settings(
                _env_file=None, DATABASE_URL="sqlite:///:memory:", OLLAMA_BASE_URL="http://localhost:11434",
                OLLAMA_MODEL="m", EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173",
                QDRANT_LOCAL_PATH=data_dir / "q", DATA_DIR=data_dir, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
            )
        )
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        enqueued: list[str] = []
        app.state.session_factory = db.session_factory
        app.state.jobs = SimpleNamespace(enqueue=enqueued.append)

        def close():
            client.__exit__(None, None, None)
            db.engine.dispose()
            tmp.cleanup()

        atexit.register(close)
        _env.update(client=client, factory=db.session_factory, enqueued=enqueued)
    return _env["client"], _env["factory"], _env["enqueued"]


def _new_doc(factory, status, doc_type, stage, reason):
    doc_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    with factory() as s:
        s.add(
            Document(
                id=doc_id, original_filename="a.pdf", file_path=f"{doc_id}/a.pdf", file_hash=doc_id,
                mime_type="application/pdf", file_size=10, page_count=1, status=status, document_type=doc_type,
                failed_stage=stage if status == "FAILED" else None,
                last_error="boom" if status == "FAILED" else None,
                review_reason=reason if status == "NEEDS_REVIEW" else None,
                uploaded_at=now, updated_at=now,
            )
        )
        s.commit()
    return doc_id


def _counts(factory, doc_id):
    with factory() as s:
        d = s.get(Document, doc_id)
        return (
            d.status, d.failed_stage, d.last_error, d.review_reason,
            s.query(ProcessingJob).filter_by(document_id=doc_id).count(),
            s.query(AuditLog).filter_by(document_id=doc_id).count(),
        )


# Feature: documind-ai, Property 45: Trigger endpoints answer 202 immediately and create exactly one job
# **Validates: Requirements 4.8, 4.9, 6.1, 23.1, 23.8**
@settings(max_examples=100, deadline=None)
@given(
    endpoint=st.sampled_from(["ocr", "extract", "retry"]),
    data=st.data(),
    doc_type=st.sampled_from(["invoice", "receipt", "contract"]),
    stage=st.sampled_from(STAGES),
    reason=st.sampled_from(REASONS),
    second=st.sampled_from(["ocr", "extract", "retry"]),
)
def test_trigger_returns_202_and_creates_exactly_one_queued_job(endpoint, data, doc_type, stage, reason, second):
    client, factory, enqueued = _ctx()
    status = data.draw(st.sampled_from(ELIGIBLE[endpoint]))
    doc_id = _new_doc(factory, status, doc_type, stage, reason)
    enqueued.clear()

    r = client.post(f"/api/documents/{doc_id}/{endpoint}")
    assert r.status_code == 202, r.text
    body = r.json()
    assert set(body) == {"job_id", "status", "job_status"}
    assert body["status"] == "PROCESSING" and body["job_status"] == "queued"
    assert enqueued == [body["job_id"]]  # handed to the runner once, after commit

    with factory() as s:
        jobs = s.query(ProcessingJob).filter_by(document_id=doc_id).all()
        assert [j.id for j in jobs] == [body["job_id"]]
        assert jobs[0].status == "queued"
        assert s.get(Document, doc_id).status == "PROCESSING"
    assert client.get(f"/api/jobs/{body['job_id']}").json()["document_id"] == doc_id
    assert [j["job_id"] for j in client.get(f"/api/documents/{doc_id}/jobs").json()] == [body["job_id"]]

    # A second trigger while the job is active: 409, nothing created.
    before = _counts(factory, doc_id)
    r2 = client.post(f"/api/documents/{doc_id}/{second}")
    assert r2.status_code == 409, r2.text
    assert _counts(factory, doc_id) == before
    assert enqueued == [body["job_id"]]


# Feature: documind-ai, Property 41: Document status changes only through the Transition_Table
# (endpoint half: no job when PROCESSING is not a permitted target)
# **Validates: Requirements 4.9, 6.3, 14.10, 23.8**
@settings(max_examples=100, deadline=None)
@given(
    endpoint=st.sampled_from(["ocr", "extract", "retry"]),
    status=st.sampled_from(ALL_STATUSES),
    doc_type=st.sampled_from(["invoice", "receipt", "contract"]),
    stage=st.sampled_from(STAGES),
    reason=st.sampled_from(REASONS),
)
def test_ineligible_trigger_answers_409_and_creates_no_job(endpoint, status, doc_type, stage, reason):
    if status in ELIGIBLE[endpoint]:
        status = "PROCESSING"  # always draw an ineligible status; PROCESSING is rejected by all three
    client, factory, enqueued = _ctx()
    doc_id = _new_doc(factory, status, doc_type, stage, reason)
    enqueued.clear()
    before = _counts(factory, doc_id)

    r = client.post(f"/api/documents/{doc_id}/{endpoint}")
    assert r.status_code == 409, r.text
    assert status in r.json()["error"]["message"]
    assert _counts(factory, doc_id) == before
    assert before[4] == 0 and enqueued == []
