"""Property test for the Transition_Table (design Property 41, Req 14.2, 14.10-14.12, 14.14, 14.15, 4.9, 6.3)."""
from __future__ import annotations

import logging
import uuid

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import func, select

from app.core.errors import ConflictError
from app.core.logging import LOGGER_NAME
from app.models.audit_log import AuditLog
from app.models.document import FAILED_STAGES, REVIEW_REASONS, Document
from app.services.status_service import (
    TRANSITIONS,
    InvalidTransitionError,
    Status,
    StatusTransitionService,
)
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

ALL_PAIRS = [(c, t) for c in Status for t in Status]
assert len(ALL_PAIRS) == 36


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _seed(session, status: Status, stage: str, reason: str) -> str:
    doc_id = str(uuid.uuid4())
    kwargs: dict = {}
    if status is Status.FAILED:
        kwargs.update(failed_stage=stage, last_error="boom")
    elif status is Status.NEEDS_REVIEW:
        kwargs.update(review_reason=reason, escalated=1)
    elif status is Status.APPROVED:
        kwargs.update(review_reason=reason, escalated=1)
    session.add(
        Document(
            id=doc_id, original_filename="a.pdf", file_path=f"{doc_id}.pdf", file_hash=doc_id,
            mime_type="application/pdf", file_size=1, status=status.value, **kwargs,
        )
    )
    session.commit()
    return doc_id


def _audit_rows(session, doc_id: str) -> list[AuditLog]:
    return list(session.scalars(select(AuditLog).where(AuditLog.document_id == doc_id)))


# Feature: documind-ai, Property 41: Document status changes only through the Transition_Table
@settings(max_examples=100, deadline=None)
@given(
    pair=st.sampled_from(ALL_PAIRS),
    seed_stage=st.sampled_from(FAILED_STAGES),
    seed_reason=st.sampled_from(REVIEW_REASONS),
    new_stage=st.sampled_from(FAILED_STAGES),
    new_reason=st.sampled_from(REVIEW_REASONS),
)
def test_status_changes_only_through_transition_table(pair, seed_stage, seed_reason, new_stage, new_reason):
    current, target = pair
    db = new_test_db()
    handler = _Capture()
    logger = logging.getLogger(LOGGER_NAME)
    logger.addHandler(handler)
    old_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        with db.session_factory() as session:
            doc_id = _seed(session, current, seed_stage, seed_reason)
            before = session.get(Document, doc_id)
            before_reason, before_stage = before.review_reason, before.failed_stage

            kwargs: dict = {}
            if target is Status.FAILED:
                kwargs.update(failed_stage=new_stage, last_error="err")
            elif target is Status.NEEDS_REVIEW:
                kwargs.update(review_reason=new_reason)

            allowed = target in TRANSITIONS[current]
            svc = StatusTransitionService()
            if allowed:
                svc.transition(session, doc_id, target, actor="test", **kwargs)
                session.commit()
                session.expire_all()
                doc = session.get(Document, doc_id)
                assert doc.status == target.value
                rows = _audit_rows(session, doc_id)
                assert len(rows) == 1
                row = rows[0]
                assert (row.previous_state, row.new_state) == (current.value, target.value)
                if target is Status.NEEDS_REVIEW:
                    assert row.review_reason == new_reason
                if target is Status.FAILED:
                    assert row.failed_stage == new_stage
                if target is Status.PROCESSING:
                    assert doc.failed_stage is None and doc.last_error is None and doc.review_reason is None
                    if current is Status.FAILED:
                        assert row.details["cleared"]["failed_stage"] == seed_stage
                        assert row.details["cleared"]["last_error"] == "boom"
                    if current in (Status.NEEDS_REVIEW, Status.APPROVED):
                        assert row.details["cleared"]["review_reason"] == seed_reason
                if current is Status.NEEDS_REVIEW and target is Status.APPROVED:
                    assert doc.review_reason == before_reason == seed_reason
            else:
                with pytest.raises(InvalidTransitionError) as exc:
                    svc.transition(session, doc_id, target, actor="test", **kwargs)
                assert isinstance(exc.value, ConflictError)  # mapped to HTTP 409
                session.rollback()
                session.expire_all()
                doc = session.get(Document, doc_id)
                assert doc.status == current.value
                assert (doc.review_reason, doc.failed_stage) == (before_reason, before_stage)
                assert _audit_rows(session, doc_id) == []
                assert session.scalar(select(func.count()).select_from(AuditLog)) == 0
                fields = [getattr(r, "fields", {}) for r in handler.records]
                assert any(
                    f.get("document_id") == doc_id and f.get("current") == current.value
                    and f.get("target") == target.value
                    for f in fields
                )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
        db.engine.dispose()


@settings(max_examples=100, deadline=None)
@given(old=st.sampled_from(["ocr_failed", "reviewed", "indexed", "escalated", "bogus"]))
def test_removed_status_values_are_rejected(old):
    with pytest.raises(ValueError):
        Status(old)
    db = new_test_db()
    try:
        with db.session_factory() as session:
            doc_id = _seed(session, Status.PENDING, "ocr", "unclassified")
            with pytest.raises(ValueError):
                StatusTransitionService().transition(session, doc_id, old, actor="test")
            session.rollback()
            assert session.get(Document, doc_id).status == "PENDING"
            assert _audit_rows(session, doc_id) == []
    finally:
        db.engine.dispose()


def test_missing_required_data_is_rejected_without_change():
    db = new_test_db()
    try:
        with db.session_factory() as session:
            doc_id = _seed(session, Status.PROCESSING, "ocr", "unclassified")
            svc = StatusTransitionService()
            for target, kw in (
                (Status.FAILED, {}),
                (Status.FAILED, {"failed_stage": "ocr"}),
                (Status.NEEDS_REVIEW, {}),
                (Status.NEEDS_REVIEW, {"review_reason": "nope"}),
            ):
                with pytest.raises(ValueError):
                    svc.transition(session, doc_id, target, actor="test", **kw)
            session.rollback()
            assert session.get(Document, doc_id).status == "PROCESSING"
            assert _audit_rows(session, doc_id) == []
    finally:
        db.engine.dispose()
