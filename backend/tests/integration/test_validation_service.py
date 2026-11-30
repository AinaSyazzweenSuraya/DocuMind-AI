"""Validation service: input selection, replacement and escalation (task 31.1; Req 7.1, 7.2, 7.10, 7.11)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.errors import ConflictError
from app.models.validation_result import ValidationResult
from app.repositories import (
    documents_repo, extraction_records_repo, review_records_repo, validation_results_repo,
)
from app.repositories.duplicate_lookup_repo import SqlDuplicateLookup
from app.services.ai.validate import RuleBasedValidator
from app.services.status_service import StatusTransitionService
from app.services.validation_service import select_validation_input, validate_document

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
GOOD = {"vendor_name": "Acme", "invoice_number": "1", "invoice_date": "2025-01-01", "total_amount": "10.00"}
BAD = {"vendor_name": "Acme"}


def _doc(s, status="COMPLETED"):
    d = documents_repo.create(
        s, original_filename="f.pdf", file_path="u/f.pdf", file_hash="h",
        mime_type="application/pdf", file_size=1,
    )
    d.document_type = "invoice"
    d.classification_confidence = 0.99
    d.status = status
    s.flush()
    return d


def _ext(s, d, data, minutes, status="succeeded"):
    extraction_records_repo.create(
        s, document_id=d.id, document_type="invoice", extraction_model="m",
        extraction_status=status, extracted_json=data, created_at=T0 + timedelta(minutes=minutes),
    )


def _rev(s, d, data, minutes):
    review_records_repo.create(
        s, document_id=d.id, reviewer_status="corrected", corrected_json=data,
        reviewed_at=T0 + timedelta(minutes=minutes),
    )


def _run(test_db, s, d):
    return validate_document(
        s, d.id, validator=RuleBasedValidator(SqlDuplicateLookup(test_db.session_factory)),
        status_service=StatusTransitionService(), confidence_threshold=0.8,
    )


def test_review_newer_than_extraction_wins(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d, {"x": 1}, 1)
        _rev(s, d, {"x": 2}, 2)
        assert select_validation_input(s, d.id) == {"x": 2}


def test_extraction_newer_than_review_loses_to_review_oi53(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _rev(s, d, {"x": 2}, 1)
        _ext(s, d, {"x": 1}, 2)
        assert select_validation_input(s, d.id) == {"x": 2}


def test_null_corrected_json_skipped(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _rev(s, d, {"x": 2}, 1)
        _rev(s, d, None, 2)
        assert select_validation_input(s, d.id) == {"x": 2}


def test_null_extracted_json_skipped_and_invalid_status_used(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d, {"x": 1}, 1, status="invalid")
        _ext(s, d, None, 2, status="failed")
        assert select_validation_input(s, d.id) == {"x": 1}


def test_no_input_conflict_and_no_rows(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d, None, 1, status="failed")
        with pytest.raises(ConflictError) as ei:
            _run(test_db, s, d)
        assert ei.value.message == "no extraction available"
        assert s.query(ValidationResult).count() == 0


def test_results_replaced_and_completed_to_needs_review(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d, GOOD, 1)
        first = _run(test_db, s, d)
        _ext(s, d, BAD, 2)
        rows = _run(test_db, s, d)
        stored = validation_results_repo.list_by_document(s, d.id)
        assert len(stored) == len(rows) == len(first)
        assert {r.id for r in stored}.isdisjoint({r.id for r in first})


def test_failing_rule_escalates_completed(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        _ext(s, d, BAD, 1)
        _run(test_db, s, d)
        s.refresh(d)
        assert d.status == "NEEDS_REVIEW" and d.escalated


def test_approved_unchanged_on_failure(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, status="APPROVED")
        _ext(s, d, BAD, 1)
        rows = _run(test_db, s, d)
        assert any(r.result == "fail" for r in rows)
        s.refresh(d)
        assert d.status == "APPROVED"
