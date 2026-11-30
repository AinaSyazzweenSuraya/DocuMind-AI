"""Property 43: approval requires strict validity (task 32.6; Req 8.4, 8.5, 8.8, 8.11)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings, strategies as st

from app.core.errors import ValidationAppError
from app.models.document import Document
from app.models.review_record import ReviewRecord
from app.schemas.review import ReviewSubmission
from app.services import review_service
from app.services.status_service import StatusTransitionService
from tests.fixtures.db import new_test_db
from tests.integration.test_review_validation import GOOD, _doc, _Validator

pytestmark = pytest.mark.property

_REQUIRED = ("merchant_name", "document_number", "transaction_date", "total_amount")
_BAD_VALUES = {"total_amount": "not-a-number", "transaction_date": "2024-13-45"}


@st.composite
def _strict_invalid(draw):
    """Corrected JSON that is strict-invalid: some required fields removed or given unparseable values."""
    broken = draw(st.sets(st.sampled_from(_REQUIRED), min_size=1))
    data = dict(GOOD)
    for name in sorted(broken):
        if name in _BAD_VALUES and draw(st.booleans()):
            data[name] = _BAD_VALUES[name]
        else:
            del data[name]
    return data, broken


def _submit(db, doc_id, body, validator):
    with db.session_factory() as s:
        return review_service.submit_review(
            s, doc_id, ReviewSubmission(**body), validator, StatusTransitionService()
        )


def _state(db, doc_id):
    with db.session_factory() as s:
        return s.get(Document, doc_id).status, s.query(ReviewRecord).count()


# Feature: documind-ai, Property 43: Approval requires strict validity
# **Validates: Requirements 8.4, 8.5, 8.8, 8.11**
@settings(max_examples=100, deadline=None)
@given(
    case=_strict_invalid(),
    reviewer_status=st.sampled_from(["approved", "corrected"]),
    failing=st.sets(st.sampled_from(["required_fields", "duplicate"])),
)
def test_strict_invalid_json_is_always_rejected_with_each_field(case, reviewer_status, failing):
    data, broken = case
    db = new_test_db()
    doc_id = _doc(db)
    acks = [{"rule": "duplicate", "reason": "ok"}] if "duplicate" in failing else []
    with pytest.raises(ValidationAppError) as e:
        _submit(
            db, doc_id,
            {"reviewer_status": reviewer_status, "corrected_json": data, "acknowledgements": acks},
            _Validator(failing=failing),
        )
    assert e.value.status == 422
    assert {f"corrected_json.{n}" for n in broken} <= set(e.value.fields)
    assert all(e.value.fields[f"corrected_json.{n}"] for n in broken)
    assert _state(db, doc_id) == ("NEEDS_REVIEW", 0)


# Feature: documind-ai, Property 43: Approval requires strict validity
# **Validates: Requirements 8.4, 8.5, 8.8, 8.11**
@settings(max_examples=100, deadline=None)
@given(
    failing=st.sets(st.sampled_from(["required_fields", "duplicate"])),
    acknowledge_duplicate=st.booleans(),
    corrected=st.booleans(),
)
def test_strict_valid_json_approves_only_without_unacknowledged_failure(failing, acknowledge_duplicate, corrected):
    db = new_test_db()
    doc_id = _doc(db)
    acks = [{"rule": "duplicate", "reason": "ok"}] if acknowledge_duplicate else []
    body = {
        "reviewer_status": "corrected" if corrected else "approved",
        "acknowledgements": acks,
        **({"corrected_json": {**GOOD, "merchant_name": "Other"}} if corrected else {}),
    }
    if acknowledge_duplicate and "duplicate" not in failing:
        with pytest.raises(ValidationAppError):  # nothing to acknowledge
            _submit(db, doc_id, body, _Validator(failing=failing))
        assert _state(db, doc_id) == ("NEEDS_REVIEW", 0)
        return
    out = _submit(db, doc_id, body, _Validator(failing=failing))
    unacknowledged = failing - ({"duplicate"} if acknowledge_duplicate else set())
    assert (out.status == "APPROVED") == (not unacknowledged)
    assert {r.rule_name for r in out.remaining_failures} == unacknowledged
    assert _state(db, doc_id) == (out.status, 1)


# Feature: documind-ai, Property 43: Approval requires strict validity
# **Validates: Requirements 8.4, 8.5, 8.8, 8.11**
@settings(max_examples=100, deadline=None)
@given(
    override=st.sampled_from([None, "receipt"]),
    corrected=st.sampled_from([None, GOOD]),
    reviewer_status=st.sampled_from(["approved", "corrected"]),
)
def test_unclassified_needs_valid_override_to_reach_approved(override, corrected, reviewer_status):
    db = new_test_db()
    doc_id = _doc(db, doc_type="unclassified", extracted=None)
    body = {"reviewer_status": reviewer_status}
    if override:
        body["document_type"] = override
    if corrected:
        body["corrected_json"] = corrected
    if override is None or corrected is None:
        with pytest.raises(ValidationAppError):
            _submit(db, doc_id, body, _Validator())
        assert _state(db, doc_id) == ("NEEDS_REVIEW", 0)
    else:
        out = _submit(db, doc_id, body, _Validator())
        assert out.status == "APPROVED" and out.document_type == override
        assert _state(db, doc_id) == ("APPROVED", 1)


def test_override_outside_the_three_types_is_rejected_by_schema():
    with pytest.raises(ValueError):
        ReviewSubmission(reviewer_status="corrected", document_type="unclassified", corrected_json=GOOD)
