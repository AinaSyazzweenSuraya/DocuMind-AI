"""Property 50: a review reason is never an error and an error is never a review reason (task 32.7).

Drives real rows through ``decide_escalation`` (via the pipeline end-of-run snapshot),
``StatusTransitionService`` and ``validation_service.validate_document`` for generated pipeline outcomes
and reviewer / Retry action sequences, and checks the design 7.3 field rules after every step.
"""
from __future__ import annotations

import uuid

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import delete

from app.core.errors import ConflictError
from app.models.document import FAILED_STAGES, REVIEW_REASONS, Document
from app.models.extraction_record import ExtractionRecord
from app.models.ocr_result import OcrResult
from app.models.validation_result import ValidationResult
from app.repositories import documents_repo, extraction_records_repo, ocr_results_repo
from app.services.ai.agent import decide_escalation
from app.services.ai.validate import ValidationRuleResult
from app.services.pipeline import _snapshot
from app.services.status_service import Status, StatusTransitionService
from app.services.validation_service import validate_document
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

THRESHOLD = 0.80
SVC = StatusTransitionService()


class _Validator:
    def __init__(self, failing: bool) -> None:
        self.failing = failing

    def validate(self, document_id, document_type, data):
        return [ValidationRuleResult(rule_name="rule_a", passed=not self.failing, details="d")]


_texts = st.lists(st.sampled_from(["", "  \n", "Invoice 42", "total 10.00"]), min_size=0, max_size=3)
_outcome = st.fixed_dictionaries(
    {
        "texts": _texts,
        "doc_type": st.sampled_from([None, "unclassified", "invoice", "receipt", "contract"]),
        "confidence": st.one_of(st.none(), st.floats(min_value=0.0, max_value=1.0, allow_nan=False)),
        "extraction": st.sampled_from([None, "succeeded", "invalid", "failed"]),
        "validation_fail": st.booleans(),
        "tech_failure": st.one_of(st.none(), st.sampled_from(FAILED_STAGES)),
    }
)
_action = st.one_of(
    st.tuples(st.just("run"), _outcome),
    st.tuples(st.just("approve"), st.none()),
    st.tuples(st.just("retry"), _outcome),
    st.tuples(st.just("revalidate"), st.booleans()),
)


def _check(doc: Document) -> None:
    s = doc.status
    if s == "NEEDS_REVIEW":
        assert doc.review_reason in REVIEW_REASONS
        assert doc.escalated
        assert doc.failed_stage is None and doc.last_error is None
    elif s == "FAILED":
        assert doc.failed_stage and doc.last_error
        assert doc.review_reason is None
    elif s in ("PENDING", "PROCESSING", "COMPLETED"):
        assert doc.review_reason is None and doc.failed_stage is None and doc.last_error is None
    elif s == "APPROVED":
        assert doc.failed_stage is None and doc.last_error is None


def _seed_outcome(session, doc_id: str, o: dict) -> None:
    for model in (OcrResult, ExtractionRecord, ValidationResult):
        session.execute(delete(model).where(model.document_id == doc_id))
    doc = session.get(Document, doc_id)
    doc.document_type = o["doc_type"]
    doc.classification_confidence = o["confidence"]
    for i, text in enumerate(o["texts"], start=1):
        ocr_results_repo.upsert_page(
            session, document_id=doc_id, page_number=i, ocr_engine="fake", status="completed", extracted_text=text
        )
    if o["extraction"] is not None:
        extraction_records_repo.create(
            session, document_id=doc_id, document_type=o["doc_type"] or "unclassified", extraction_model="m",
            extraction_status=o["extraction"],
            extracted_json={"k": 1} if o["extraction"] != "failed" else None,
        )
    if o["validation_fail"]:
        session.add(ValidationResult(
            id=str(uuid.uuid4()), document_id=doc_id, validation_rule="rule_a", result="fail", details="d"
        ))
    session.flush()


def _run(session, doc_id: str, o: dict) -> str:
    """One pipeline run from PROCESSING; returns 'failed' or 'uncertain' or 'clean'."""
    if o["tech_failure"] is not None:
        if o["tech_failure"] == "indexing":
            documents_repo.set_index_status(session, doc_id, "failed")  # Indexer._mark_failed (Req 9.2)
        SVC.transition(
            session, doc_id, Status.FAILED, actor="worker", failed_stage=o["tech_failure"], last_error="boom"
        )
        return "failed"
    _seed_outcome(session, doc_id, o)
    if not any(x.strip() for x in o["texts"]):
        # indexing stage with empty OCR text: no chunks, index_status=failed, no error (Req 9.2)
        documents_repo.set_index_status(session, doc_id, "failed")
    escalate, reason = decide_escalation(_snapshot(session, doc_id), THRESHOLD)
    if escalate:
        SVC.transition(
            session, doc_id, Status.NEEDS_REVIEW, actor="worker", review_reason=reason, escalated=True
        )
        return "uncertain"
    SVC.transition(session, doc_id, Status.COMPLETED, actor="worker")
    return "clean"


# Feature: documind-ai, Property 50: A review reason is never an error, and an error is never a review reason
@settings(max_examples=100, deadline=None)
@given(actions=st.lists(_action, min_size=1, max_size=8))
def test_review_reason_is_never_an_error(actions):
    db = new_test_db()
    try:
        with db.session_factory() as session:
            doc_id = str(uuid.uuid4())
            session.add(Document(
                id=doc_id, original_filename="a.pdf", file_path=f"{doc_id}.pdf", file_hash=doc_id,
                mime_type="application/pdf", file_size=1, status="PENDING",
            ))
            session.commit()
            doc = session.get(Document, doc_id)
            _check(doc)

            for kind, arg in actions:
                session.expire_all()
                doc = session.get(Document, doc_id)
                status = Status(doc.status)
                if kind in ("run", "retry"):
                    allowed = (
                        (status is Status.PENDING) if kind == "run"
                        else status in (Status.FAILED, Status.NEEDS_REVIEW, Status.COMPLETED, Status.APPROVED)
                    )
                    if not allowed:
                        continue
                    SVC.transition(session, doc_id, Status.PROCESSING, actor="test")
                    session.flush()
                    session.expire_all()
                    _check(session.get(Document, doc_id))
                    outcome = _run(session, doc_id, arg)
                    session.flush()
                    session.expire_all()
                    doc = session.get(Document, doc_id)
                    # uncertainty never FAILED; a technical failure never NEEDS_REVIEW
                    if outcome == "failed":
                        assert doc.status == "FAILED" and doc.review_reason is None
                        assert doc.failed_stage == arg["tech_failure"] and doc.last_error
                        if arg["tech_failure"] == "indexing":
                            assert doc.index_status == "failed"
                    else:
                        assert doc.status in ("NEEDS_REVIEW", "COMPLETED")
                        assert (doc.status == "NEEDS_REVIEW") == (outcome == "uncertain")
                        if not any(x.strip() for x in arg["texts"]):
                            # empty text at indexing: review, not error (Req 14.9, 14.14)
                            assert doc.status == "NEEDS_REVIEW" and doc.review_reason == "empty_text"
                            assert doc.index_status == "failed"
                            assert doc.failed_stage is None and doc.last_error is None
                elif kind == "approve":
                    if status is Status.NEEDS_REVIEW:
                        SVC.transition(session, doc_id, Status.APPROVED, actor="reviewer")
                elif kind == "revalidate":
                    if status is Status.COMPLETED:
                        try:
                            validate_document(
                                session, doc_id, validator=_Validator(arg), status_service=SVC,
                                confidence_threshold=THRESHOLD,
                            )
                        except ConflictError:
                            pass  # no extraction available: status untouched
                        session.flush()
                        session.expire_all()
                        doc = session.get(Document, doc_id)
                        if doc.status == "NEEDS_REVIEW":
                            assert doc.review_reason == "validation_failed"
                        else:
                            assert doc.status == "COMPLETED"
                session.commit()
                session.expire_all()
                _check(session.get(Document, doc_id))
    finally:
        db.engine.dispose()
