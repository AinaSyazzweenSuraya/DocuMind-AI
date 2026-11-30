"""Property 54: a document_type override on extract is accepted only from NEEDS_REVIEW and is fully recorded
(Req 6.11, 6.12, 6.13, 6.14, 14.11). The JobRunner is replaced by a recording fake, so no stage ever runs.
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
VALID_TYPES = ["invoice", "receipt", "contract"]
CURRENT_TYPES = ["invoice", "receipt", "contract", "unclassified"]
REASONS = ["low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed"]
INVALID_VALUES = st.one_of(
    st.sampled_from(["unclassified", "memo", "", "Invoice", "INVOICE", " invoice"]),
    st.text(max_size=12).filter(lambda t: t not in VALID_TYPES),
    st.integers(),
    st.booleans(),
)

_env = {}


def _ctx():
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


def _new_doc(factory, status, doc_type, reason):
    doc_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    with factory() as s:
        s.add(
            Document(
                id=doc_id, original_filename="a.pdf", file_path=f"{doc_id}/a.pdf", file_hash=doc_id,
                mime_type="application/pdf", file_size=10, page_count=1, status=status, document_type=doc_type,
                failed_stage="ocr" if status == "FAILED" else None,
                last_error="boom" if status == "FAILED" else None,
                review_reason=reason if status == "NEEDS_REVIEW" else None,
                uploaded_at=now, updated_at=now,
            )
        )
        s.commit()
    return doc_id


def _snapshot(factory, doc_id):
    with factory() as s:
        d = s.get(Document, doc_id)
        return (
            d.status, d.document_type, d.review_reason, d.failed_stage, d.last_error,
            s.query(ProcessingJob).filter_by(document_id=doc_id).count(),
            s.query(AuditLog).filter_by(document_id=doc_id).count(),
        )


def _total_jobs(factory):
    with factory() as s:
        return s.query(ProcessingJob).count()


# Feature: documind-ai, Property 54: A document_type override on extract is accepted only from NEEDS_REVIEW and is fully recorded
# **Validates: Requirements 6.11, 6.12, 6.13, 6.14, 14.11**
@settings(max_examples=100, deadline=None)
@given(
    status=st.sampled_from(ALL_STATUSES),
    current=st.sampled_from(CURRENT_TYPES),
    reason=st.sampled_from(REASONS),
    override=st.sampled_from(VALID_TYPES),
)
def test_valid_override_accepted_only_from_needs_review_and_fully_recorded(status, current, reason, override):
    client, factory, enqueued = _ctx()
    doc_id = _new_doc(factory, status, current, reason)
    enqueued.clear()
    before = _snapshot(factory, doc_id)
    jobs_before = _total_jobs(factory)

    r = client.post(f"/api/documents/{doc_id}/extract", json={"document_type": override})

    if status != "NEEDS_REVIEW":
        assert r.status_code == 409, r.text
        assert status in r.json()["error"]["message"]
        assert _snapshot(factory, doc_id) == before
        assert _total_jobs(factory) == jobs_before and enqueued == []
        return

    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert enqueued == [job_id]
    with factory() as s:
        d = s.get(Document, doc_id)
        assert d.status == "PROCESSING" and d.document_type == override and d.review_reason is None
        jobs = s.query(ProcessingJob).filter_by(document_id=doc_id).all()
        assert [j.id for j in jobs] == [job_id] and jobs[0].start_stage == "extraction"
        rows = s.query(AuditLog).filter_by(document_id=doc_id).all()
        ov = [a for a in rows if (a.details or {}).get("event") == "document_type_override"]
        assert len(ov) == 1
        assert ov[0].reason == "reviewer override" and ov[0].created_at is not None
        assert ov[0].details["previous_type"] == current and ov[0].details["new_type"] == override
        trans = [a for a in rows if a.previous_state == "NEEDS_REVIEW" and a.new_state == "PROCESSING"]
        assert len(trans) == 1 and trans[0].details["cleared"]["review_reason"] == reason
    assert _total_jobs(factory) == jobs_before + 1


# Feature: documind-ai, Property 54: A document_type override on extract is accepted only from NEEDS_REVIEW and is fully recorded
# **Validates: Requirements 6.11, 6.12, 6.13, 6.14, 14.11**
@settings(max_examples=100, deadline=None)
@given(
    status=st.sampled_from(ALL_STATUSES),
    current=st.sampled_from(CURRENT_TYPES),
    reason=st.sampled_from(REASONS),
    value=INVALID_VALUES,
)
def test_invalid_override_is_a_validation_error_and_changes_nothing(status, current, reason, value):
    client, factory, enqueued = _ctx()
    doc_id = _new_doc(factory, status, current, reason)
    enqueued.clear()
    before = _snapshot(factory, doc_id)
    jobs_before = _total_jobs(factory)

    r = client.post(f"/api/documents/{doc_id}/extract", json={"document_type": value})

    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "document_type" in err["fields"]
    assert _snapshot(factory, doc_id) == before
    assert _total_jobs(factory) == jobs_before and enqueued == []


# Feature: documind-ai, Property 54: A document_type override on extract is accepted only from NEEDS_REVIEW and is fully recorded
# **Validates: Requirements 6.11, 6.12, 6.13, 6.14, 14.11**
@settings(max_examples=100, deadline=None)
@given(body=st.one_of(st.none(), st.sampled_from(VALID_TYPES).map(lambda t: {"document_type": t})))
def test_unknown_document_is_404_and_creates_nothing(body):
    client, factory, enqueued = _ctx()
    enqueued.clear()
    jobs_before = _total_jobs(factory)
    r = client.post(f"/api/documents/{uuid.uuid4()}/extract", **({} if body is None else {"json": body}))
    assert r.status_code == 404, r.text
    assert _total_jobs(factory) == jobs_before and enqueued == []
