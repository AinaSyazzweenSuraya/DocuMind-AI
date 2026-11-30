"""Property 10: classification uncertainty is a review reason; only a technical failure is an error (task 23.5)."""
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.repositories import jobs_repo
from app.services.ai.classify import OllamaClassifier
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeOcrEngine, FakeOllamaClient, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _upload

pytestmark = pytest.mark.property

THRESHOLD = 0.7
_text = st.text(alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=40)
_empty = st.sampled_from(["", "   ", "\n\t "])
_conf = st.integers(min_value=0, max_value=100).map(lambda n: n / 100)
_bad_type = st.sampled_from(["other", "memo", "letter", "", "unclassified", "receipt2"])
_failure = st.sampled_from(["unreachable", "error", "timeout", "unparsable"])

_outcome = st.one_of(
    st.tuples(st.just("empty"), _empty, st.none()),
    st.tuples(st.just("typed"), _text, st.tuples(st.sampled_from(["invoice", "receipt", "contract"]), _conf)),
    st.tuples(st.just("out_of_set"), _text, st.tuples(_bad_type, _conf)),
    st.tuples(st.just("failure"), _text, _failure),
)


def _client(kind, payload):
    if kind == "typed":
        return FakeOllamaClient([{"document_type": payload[0], "confidence": payload[1]}])
    if kind == "out_of_set":
        return FakeOllamaClient([{"document_type": payload[0], "confidence": payload[1]}])
    if kind == "failure":
        if payload == "unparsable":
            return FakeOllamaClient(default="not json at all")
        msg = {"unreachable": "connection refused", "error": "HTTP 500", "timeout": "timed out after 60s"}[payload]
        return FakeOllamaClient([LlmUnavailable(msg)])
    return FakeOllamaClient([{"document_type": "invoice", "confidence": 0.99}])


# Feature: documind-ai, Property 10: Classification uncertainty is a review reason, and only a technical failure is an error
# **Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 14.9**
@settings(max_examples=100, deadline=None)
@given(outcome=_outcome)
def test_classification_outcome_mapping(outcome):
    kind, text, payload = outcome
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        doc_id, job_id = _upload(db, tmp_path, make_pdf_bytes(1), pages=1)
        settings_ = _settings(tmp_path)
        settings_.STAGE_MAX_RETRIES = 3
        client = _client(kind, payload)
        classifier = OllamaClassifier(client, PromptRegistry(num_ctx=8192))
        deps = StageDeps(ocr_engine=lambda: FakeOcrEngine(default_text=text), classifier=lambda: classifier)
        runner = JobRunner(db.session_factory, settings_, executor=make_executor(settings_, deps, sleep=lambda s: None))
        try:
            runner.enqueue(job_id).result(30)
        finally:
            runner.shutdown(wait=True)

        with db.session_factory() as s:
            d, j = s.get(Document, doc_id), jobs_repo.get(s, job_id)
            audits = s.scalars(select(AuditLog).where(AuditLog.document_id == doc_id)).all()
            final = [a for a in audits if a.new_state == d.status]
            details = " ".join(f"{a.review_reason} {a.failed_stage}" for a in final)

            def uncertain(reason, doc_type, conf):
                assert (d.document_type, d.classification_confidence) == (doc_type, conf)
                assert (d.status, d.review_reason, d.failed_stage, d.last_error) == ("NEEDS_REVIEW", reason, None, None)
                assert j.status == "succeeded" and j.stage_progress["classification"]["status"] == "succeeded"
                assert "extraction" not in j.stage_progress
                assert reason in details

            if kind == "empty":
                assert client.calls == []
                uncertain("empty_text", "unclassified", None)
            elif kind == "typed" and payload[1] >= THRESHOLD:
                assert (d.document_type, d.classification_confidence) == (payload[0], payload[1])
                # Proceeds to extraction (not configured here, so a later stage may end the run).
                assert d.review_reason not in ("empty_text", "unclassified", "low_confidence")
                assert d.failed_stage != "classification"
                assert j.stage_progress["classification"]["status"] == "succeeded"
                assert "extraction" in j.stage_progress
            elif kind == "typed":
                uncertain("low_confidence", payload[0], payload[1])
            elif kind == "out_of_set":
                uncertain("unclassified", "unclassified", None)
            else:
                assert (d.status, d.failed_stage, d.review_reason) == ("FAILED", "classification", None)
                assert d.last_error and j.status == "failed"
                assert "classification" in details
                assert len(client.calls) == (8 if payload == "unparsable" else 4)
