"""Phase 3 recovery scenarios (task 26.3; design 23; Req 23.14, 23.8, 23.10, 23.11, 6.7, 6.8, 6.12).

Scenario 2 (classification technical failure + Retry), 3a (extraction technical failure + Retry),
3b (invalid extraction -> NEEDS_REVIEW, then re-extract) and 9 (extract override outside NEEDS_REVIEW).
Every case asserts the resulting status and fields and that each observed ``audit_log`` transition is an edge
of ``TRANSITIONS`` (``document_type_override`` rows are not transitions and are excluded).

Detailed coverage elsewhere: test_retry_classification.py, test_retry_extraction.py,
test_classification_stage.py, test_extraction_stage.py, tests/api/test_extract_endpoint.py.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from app.repositories import extraction_records_repo
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import ExtractionOutcome
from app.services.ai.ollama_client import LlmUnavailable
from app.services.status_service import TRANSITIONS, Status
from tests.api.test_ocr_and_job_endpoints import _uploaded, _wait_terminal, ctx  # noqa: F401
from tests.fixtures.fakes import (
    FakeClassifier, FakeExtractor, FakeOcrEngine, make_pdf_bytes, pipeline_stages,
)
from tests.integration.test_pipeline import _snap, _upload
from tests.integration.test_retry_classification import (
    _failed_at_classification, _ocr_snapshot, _retry as _retry_classification,
)
from tests.api.test_extract_endpoint import _set as _set_doc
from tests.integration.test_retry_extraction import (
    _failed_at_extraction, _go as _go_extraction, _records, _retry as _retry_extraction,
)

_INVALID = ExtractionOutcome('{"total": 1}', {"total": 1}, "invalid", "bad")


def _assert_transitions_valid(session_factory, document_id=None):
    """Every audit_log row that records a status change is an edge of TRANSITIONS."""
    with session_factory() as s:
        q = select(AuditLog)
        if document_id:
            q = q.where(AuditLog.document_id == document_id)
        seen = []
        for r in s.scalars(q).all():
            if (r.details or {}).get("event") == "document_type_override":
                continue
            seen.append((r.previous_state, r.new_state))
            assert Status(r.new_state) in TRANSITIONS[Status(r.previous_state)], (r.previous_state, r.new_state)
        return seen


# ---- 2: classification technical failure, then Retry ----------------------------------------------------------

@pytest.mark.parametrize(
    "result,status,reason",
    [
        (ClassificationResult("invoice", 0.95), "COMPLETED", None),
        (ClassificationResult("invoice", 0.1), "NEEDS_REVIEW", "low_confidence"),
    ],
    ids=["completed", "needs-review"],
)
def test_2_classification_failure_keeps_ocr_data_and_retry_reaches_outcome(test_db, tmp_path, result, status, reason):
    doc_id = _failed_at_classification(test_db, tmp_path)
    with test_db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert d.last_error and d.document_type is None and (tmp_path / d.file_path).exists()
    ocr_before = _ocr_snapshot(test_db, doc_id)
    assert ocr_before  # OCR data kept
    job_id, stage = _retry_classification(test_db, doc_id)
    assert stage == "classification"
    engine = FakeOcrEngine(default_text="other")
    _go_extraction(test_db, tmp_path, job_id, FakeExtractor(), FakeClassifier(result), engine)
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert engine.calls == [] and _ocr_snapshot(test_db, doc_id) == ocr_before
    assert (d.status, d.review_reason, d.failed_stage) == (status, reason, None)
    assert j.status == "succeeded" and d.document_type == "invoice"
    seen = _assert_transitions_valid(test_db.session_factory, doc_id)
    assert ("PROCESSING", "FAILED") in seen and ("FAILED", "PROCESSING") in seen


# ---- 3a: extraction technical failure, then Retry creates a new row -------------------------------------------

@pytest.mark.parametrize(
    "extractor,status,reason,statuses",
    [
        (FakeExtractor(), "COMPLETED", None, ["failed", "succeeded"]),
        (FakeExtractor(_INVALID), "NEEDS_REVIEW", "extraction_invalid", ["failed", "invalid"]),
    ],
    ids=["completed", "invalid"],
)
def test_3a_extraction_failure_then_retry_creates_new_row(test_db, tmp_path, extractor, status, reason, statuses):
    doc_id = _failed_at_extraction(test_db, tmp_path)
    with test_db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert d.last_error and (d.document_type, d.classification_confidence) == ("invoice", 0.95)
    job_id, stage = _retry_extraction(test_db, doc_id)
    assert stage == "extraction"
    _go_extraction(test_db, tmp_path, job_id, extractor,
                   FakeClassifier(ClassificationResult("other", 0.1)), FakeOcrEngine(default_text="other"))
    d, j, _ = _snap(test_db, doc_id, job_id)
    assert (d.status, d.review_reason, d.failed_stage) == (status, reason, None)
    assert _records(test_db, doc_id) == statuses
    seen = _assert_transitions_valid(test_db.session_factory, doc_id)
    assert ("PROCESSING", "FAILED") in seen and ("FAILED", "PROCESSING") in seen


# ---- 3b: invalid extraction -> NEEDS_REVIEW, then re-extract --------------------------------------------------

def test_3b_invalid_extraction_needs_review_then_reextract_moves_to_processing(ctx, monkeypatch):  # noqa: F811
    import tests.api.test_ocr_and_job_endpoints as base

    fake = FakeExtractor(_INVALID)
    classifier = FakeClassifier(ClassificationResult("invoice", 0.95))
    monkeypatch.setattr(base, "pipeline_stages",
                        lambda ocr: pipeline_stages(ocr, classifier=classifier, extractor=fake))
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    with factory() as s:
        d = s.get(Document, doc_id)
        assert (d.status, d.review_reason, d.failed_stage, d.last_error) == (
            "NEEDS_REVIEW", "extraction_invalid", None, None)
        assert [r.extraction_status for r in extraction_records_repo.list_by_document(s, doc_id)] == ["invalid"]
    fake.outcome = FakeExtractor().outcome  # the re-extraction now yields a valid result
    r = c.post(f"/api/documents/{doc_id}/extract")
    assert r.status_code == 202 and r.json()["status"] == "PROCESSING"
    _wait_terminal(factory, doc_id)
    with factory() as s:
        d = s.get(Document, doc_id)
        assert (d.status, d.review_reason, d.failed_stage) == ("COMPLETED", None, None)
        assert [x.extraction_status for x in extraction_records_repo.list_by_document(s, doc_id)] == [
            "invalid", "succeeded"]
        assert s.get(ProcessingJob, r.json()["job_id"]).start_stage == "extraction"
    assert ("NEEDS_REVIEW", "PROCESSING") in _assert_transitions_valid(factory, doc_id)


# ---- 9: extract override outside NEEDS_REVIEW -----------------------------------------------------------------

@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "APPROVED"])
def test_9_extract_override_outside_needs_review_is_409_naming_status_no_change(ctx, status):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    _set_doc(factory, doc_id, status, "invoice")

    def snap():
        with factory() as s:
            d = s.get(Document, doc_id)
            return (d.status, d.document_type, d.classification_confidence, d.review_reason, d.failed_stage,
                    s.query(ProcessingJob).count(), s.query(AuditLog).count())

    before = snap()
    r = c.post(f"/api/documents/{doc_id}/extract", json={"document_type": "receipt"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT" and status in r.json()["error"]["message"]
    assert snap() == before
    with factory() as s:
        assert not [a for a in s.query(AuditLog).filter_by(document_id=doc_id)
                    if (a.details or {}).get("event") == "document_type_override"]
