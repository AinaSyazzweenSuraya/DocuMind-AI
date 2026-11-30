"""Property 11: extraction outcome is a deterministic function of eligibility and LLM output (task 25.3)."""
import json
import tempfile
from pathlib import Path

import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from sqlalchemy import text

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.processing_job import ProcessingJob
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import OllamaExtractor
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.api.test_ocr_and_job_endpoints import _uploaded
from tests.fixtures.db import make_alembic_config, new_test_db
from tests.fixtures.fakes import FakeClassifier, FakeOcrEngine, FakeOllamaClient, make_pdf_bytes, pipeline_stages
from tests.integration.test_pipeline import _settings, _upload

pytestmark = pytest.mark.property

_VALID = {
    "invoice": {"vendor_name": "Acme", "invoice_number": "A1", "invoice_date": "2024-01-02", "total_amount": "10.00"},
    "receipt": {"merchant_name": "Shop", "document_number": "R1", "transaction_date": "2024-01-02", "total_amount": 5},
    "contract": {"parties": ["A", "B"], "effective_date": "2024-01-01"},
}
_types = st.sampled_from(["invoice", "receipt", "contract"])
_llm = st.sampled_from(["valid", "invalid", "non_json", "unavailable", "timeout"])


def _client(llm, doc_type):
    if llm == "valid":
        return FakeOllamaClient([_VALID[doc_type]])
    if llm == "invalid":
        return FakeOllamaClient([{"unexpected": 1}])  # an object that fails the strict schema
    if llm == "non_json":
        return FakeOllamaClient(default="not json at all")
    if llm == "unavailable":
        return FakeOllamaClient([LlmUnavailable("connection refused")])
    return FakeOllamaClient([TimeoutError("timed out after 120s")])


# Feature: documind-ai, Property 11: Extraction outcome is a deterministic function of eligibility and LLM output
# **Validates: Requirements 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 6.8, 6.9**
@settings(max_examples=100, deadline=None)
@given(doc_type=_types, llm=_llm)
def test_eligible_extraction_outcome_mapping(doc_type, llm):
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        doc_id, job_id = _upload(db, tmp_path, make_pdf_bytes(1), pages=1)
        settings_ = _settings(tmp_path)
        settings_.STAGE_MAX_RETRIES = 3
        client = _client(llm, doc_type)
        extractor = OllamaExtractor(client, PromptRegistry(num_ctx=8192))
        classifier = FakeClassifier(ClassificationResult(doc_type, 0.95))
        deps = StageDeps(
            ocr_engine=lambda: FakeOcrEngine(default_text="some text"),
            classifier=lambda: classifier, extractor=lambda: extractor,
        )
        runner = JobRunner(db.session_factory, settings_, executor=make_executor(settings_, deps, sleep=lambda s: None))
        try:
            runner.enqueue(job_id).result(30)
        finally:
            runner.shutdown(wait=True)

        out = tmp_path / "extracted" / f"{doc_id}.json"
        with db.session_factory() as s:
            d = s.get(Document, doc_id)
            rows = s.query(ExtractionRecord).filter_by(document_id=doc_id).all()
            assert len(rows) == 1  # exactly one record for the extraction run
            status = rows[0].extraction_status
            if llm == "valid":
                assert status == "succeeded" and out.exists()
                assert json.loads(out.read_text("utf-8")) == rows[0].extracted_json
                assert d.status == "COMPLETED"
            elif llm in ("invalid", "non_json"):
                assert status == ("invalid" if llm == "invalid" else "failed")
                assert not out.exists()
                assert (d.status, d.review_reason, d.failed_stage, d.last_error) == (
                    "NEEDS_REVIEW", "extraction_invalid", None, None
                )
            else:
                assert status == "failed" and not out.exists()
                assert (d.status, d.failed_stage) == ("FAILED", "extraction") and d.last_error


def _build_app(tmp_path):
    url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    eng = create_db_engine(url, 5000)
    with eng.connect() as conn:
        alembic_command.upgrade(make_alembic_config(conn), "head")
        conn.commit()
    eng.dispose()
    cfg = Settings(
        _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
    )
    return create_app(cfg, stages=pipeline_stages(FakeOcrEngine(default_text="hi")))


_rejection = st.sampled_from([
    ("missing", None, 404),
    ("type", "unclassified", 422),
    ("type", None, 422),
    ("status", "PROCESSING", 409),
])


# Feature: documind-ai, Property 11: Extraction outcome is a deterministic function of eligibility and LLM output
# **Validates: Requirements 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 6.8, 6.9**
@settings(max_examples=100, deadline=None)
@given(case=_rejection)
def test_rejected_extract_creates_no_job_and_no_record(case):
    kind, value, expected = case
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        app = _build_app(tmp_path)
        with TestClient(app, raise_server_exceptions=False) as c:
            factory = app.state.session_factory
            try:
                doc_id = "nope"
                if kind != "missing":
                    doc_id = _uploaded(c, factory)
                    with factory() as s:
                        s.execute(
                            text("UPDATE documents SET status=:s, document_type=:t, review_reason=:r WHERE id=:i"),
                            {"s": "PROCESSING" if kind == "status" else "NEEDS_REVIEW",
                             "t": "invoice" if kind == "status" else value, "i": doc_id,
                             "r": None if kind == "status" else "unclassified"},
                        )
                        s.commit()
                with factory() as s:
                    before = (s.query(ProcessingJob).count(), s.query(AuditLog).count())
                r = c.post(f"/api/documents/{doc_id}/extract")
                assert r.status_code == expected
                with factory() as s:
                    assert (s.query(ProcessingJob).count(), s.query(AuditLog).count()) == before
                    assert s.query(ExtractionRecord).count() == 0
                assert not (tmp_path / "extracted").exists() or not list((tmp_path / "extracted").glob("*.json"))
            finally:
                app.state.jobs.shutdown(wait=True)
