"""Property 15: validation is idempotent and deterministic (task 31.4; Req 20.8, 7.9)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings

from app.models.validation_result import ValidationResult
from app.repositories import documents_repo, extraction_records_repo
from app.repositories.duplicate_lookup_repo import SqlDuplicateLookup
from app.services.ai.validate import RuleBasedValidator
from app.services.status_service import StatusTransitionService
from app.services.validation_service import validate_document
from sqlalchemy import select
from tests.fixtures.db import new_test_db
from tests.fixtures.strategies import validation_idempotence_case

pytestmark = pytest.mark.property

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _make(s, n, data, status, minutes):
    d = documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
        mime_type="application/pdf", file_size=1,
    )
    d.document_type = "invoice"
    d.classification_confidence = 0.99
    d.status = status
    if status == "NEEDS_REVIEW":
        d.review_reason = "validation_failed"
    d.uploaded_at = T0 + timedelta(minutes=minutes)
    extraction_records_repo.create(
        s, document_id=d.id, document_type="invoice", extraction_model="m",
        extraction_status="succeeded", extracted_json=data,
    )
    s.flush()
    return d


def _snapshot(s, doc_id):
    rows = s.scalars(select(ValidationResult).where(ValidationResult.document_id == doc_id)).all()
    return sorted((r.validation_rule, r.result, r.details) for r in rows)


# Feature: documind-ai, Property 15: Validation is idempotent and deterministic
# **Validates: Requirements 20.8, 7.9**
@settings(max_examples=100, deadline=None)
@given(case=validation_idempotence_case())
def test_validation_is_idempotent_and_deterministic(case):
    data, with_duplicate, status = case
    db = new_test_db()
    validator = RuleBasedValidator(SqlDuplicateLookup(db.session_factory))
    with db.session_factory() as s:
        if with_duplicate:
            _make(s, 1, data, "COMPLETED", 0)
        doc = _make(s, 2, data, status, 1)
        s.commit()
        doc_id = doc.id

    snapshots = []
    for _ in range(3):
        with db.session_factory() as s:
            validate_document(
                s, doc_id, validator=validator, status_service=StatusTransitionService(),
                confidence_threshold=0.8,
            )
            s.commit()
        with db.session_factory() as s:
            snapshots.append(_snapshot(s, doc_id))

    assert snapshots[0] == snapshots[1] == snapshots[2]
    rules = [r[0] for r in snapshots[0]]
    assert rules and len(rules) == len(set(rules))  # exactly one row per rule
    if with_duplicate:
        assert any(r[0] == "duplicate" for r in snapshots[0])
