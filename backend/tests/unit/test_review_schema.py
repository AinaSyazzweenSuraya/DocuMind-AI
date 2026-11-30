"""Review request schema validation (task 32.1; Req 8.3, 8.7, 8.12, 8.13)."""
import pytest
from pydantic import ValidationError

from app.schemas.review import NON_DATA_RULES, ReviewSubmission


def _locs(exc: ValidationError) -> list[str]:
    return [".".join(str(p) for p in e["loc"]) for e in exc.errors()]


def test_non_data_rules_constant():
    assert NON_DATA_RULES == {"duplicate"}


def test_missing_reviewer_status_names_field():
    with pytest.raises(ValidationError) as ei:
        ReviewSubmission.model_validate({})
    assert "reviewer_status" in _locs(ei.value)


def test_invalid_reviewer_status_names_field():
    with pytest.raises(ValidationError) as ei:
        ReviewSubmission.model_validate({"reviewer_status": "rejected"})
    assert "reviewer_status" in _locs(ei.value)


@pytest.mark.parametrize("reason", ["", "   "])
def test_empty_reason_rejected(reason):
    with pytest.raises(ValidationError) as ei:
        ReviewSubmission.model_validate(
            {"reviewer_status": "approved", "acknowledgements": [{"rule": "duplicate", "reason": reason}]}
        )
    assert any(loc.endswith("reason") for loc in _locs(ei.value))


def test_valid_submission_and_override_alias():
    s = ReviewSubmission.model_validate(
        {
            "reviewer_status": "corrected",
            "corrected_json": {"a": 1},
            "document_type_override": "receipt",
            "acknowledgements": [{"rule": "duplicate", "reason": "same file re-sent"}],
        }
    )
    assert s.document_type == "receipt" and s.acknowledgements[0].rule == "duplicate"


def test_invalid_document_type_rejected():
    with pytest.raises(ValidationError):
        ReviewSubmission.model_validate({"reviewer_status": "approved", "document_type": "unclassified"})
