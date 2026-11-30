"""Review validation phase (task 32.2; Req 8.4, 8.5, 8.6, 8.7, 8.11, 8.13, 8.14)."""
import pytest

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models.document import Document
from app.models.review_record import ReviewRecord
from app.repositories import documents_repo, extraction_records_repo
from app.schemas.review import ReviewSubmission
from app.services import review_service
from app.services.ai.validate import ValidationRuleResult
from app.services.status_service import Status, StatusTransitionService

GOOD = {"merchant_name": "Shop", "document_number": "R1", "transaction_date": "2024-01-02", "total_amount": "5.00"}


class _Validator:
    def __init__(self, failing=()):
        self.failing = set(failing)

    def validate(self, document_id, document_type, data):
        return [ValidationRuleResult(r, r not in self.failing, None if r not in self.failing else "bad")
                for r in ("required_fields", "duplicate")]


def _doc(db, status="NEEDS_REVIEW", doc_type="receipt", extracted=GOOD):
    with db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename="x.pdf", file_path="u/x.pdf", file_hash=f"h{status}{doc_type}",
            mime_type="application/pdf", file_size=1,
        )
        s.flush()
        if doc_type != "unclassified":
            documents_repo.set_classification(s, d.id, doc_type, 0.9)
        else:
            documents_repo.set_classification(s, d.id, "unclassified", None)
        if extracted is not None:
            extraction_records_repo.create(
                s, document_id=d.id, document_type=doc_type, extraction_model="m",
                extraction_status="succeeded", extracted_json=extracted,
            )
        svc = StatusTransitionService()
        path = {
            "PENDING": [], "PROCESSING": ["PROCESSING"], "COMPLETED": ["PROCESSING", "COMPLETED"],
            "FAILED": ["PROCESSING", "FAILED"], "NEEDS_REVIEW": ["PROCESSING", "NEEDS_REVIEW"],
            "APPROVED": ["PROCESSING", "NEEDS_REVIEW", "APPROVED"],
        }[status]
        for step in path:
            svc.transition(s, d.id, Status(step), actor="t", review_reason="unclassified",
                           failed_stage="ocr", last_error="e")
        s.commit()
        return d.id


def _run(db, doc_id, body, validator=None):
    with db.session_factory() as s:
        try:
            return review_service.validate_submission(s, doc_id, ReviewSubmission(**body), validator or _Validator())
        finally:
            s.rollback()


def _unchanged(db, doc_id, status):
    with db.session_factory() as s:
        assert s.get(Document, doc_id).status == status
        assert s.query(ReviewRecord).count() == 0


def test_unknown_document_is_404(test_db):
    with pytest.raises(NotFoundError):
        _run(test_db, "missing", {"reviewer_status": "approved"})


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "APPROVED"])
def test_non_needs_review_is_409_naming_status_even_for_invalid_body(test_db, status):
    doc_id = _doc(test_db, status)
    with pytest.raises(ConflictError) as e:
        _run(test_db, doc_id, {"reviewer_status": "corrected", "corrected_json": {"bogus": 1}})
    assert status in str(e.value) and e.value.status == 409
    _unchanged(test_db, doc_id, status)


def test_approve_uses_latest_extracted_json(test_db):
    doc_id = _doc(test_db)
    out = _run(test_db, doc_id, {"reviewer_status": "approved"})
    assert out.effective_json == GOOD and out.effective_type == "receipt" and out.failing_rules == []


def test_strict_failures_list_each_field(test_db):
    doc_id = _doc(test_db)
    with pytest.raises(ValidationAppError) as e:
        _run(test_db, doc_id, {"reviewer_status": "corrected", "corrected_json": {"merchant_name": "S", "total_amount": "x"}})
    assert e.value.status == 422
    assert {"corrected_json.document_number", "corrected_json.transaction_date",
            "corrected_json.total_amount"} <= set(e.value.fields)
    _unchanged(test_db, doc_id, "NEEDS_REVIEW")


def test_no_extracted_json_requires_corrected_json(test_db):
    doc_id = _doc(test_db, extracted=None)
    with pytest.raises(ValidationAppError) as e:
        _run(test_db, doc_id, {"reviewer_status": "approved"})
    assert "corrected_json" in e.value.fields


def test_override_rejected_for_classified_document(test_db):
    doc_id = _doc(test_db)
    with pytest.raises(ValidationAppError) as e:
        _run(test_db, doc_id, {"reviewer_status": "approved", "document_type": "invoice"})
    assert "document_type" in e.value.fields
    _unchanged(test_db, doc_id, "NEEDS_REVIEW")


def test_unclassified_needs_override_and_corrected_json(test_db):
    doc_id = _doc(test_db, doc_type="unclassified", extracted=None)
    with pytest.raises(ValidationAppError) as e:
        _run(test_db, doc_id, {"reviewer_status": "corrected", "corrected_json": GOOD})
    assert "document_type" in e.value.fields
    with pytest.raises(ValidationAppError) as e:
        _run(test_db, doc_id, {"reviewer_status": "corrected", "document_type": "receipt"})
    assert "corrected_json" in e.value.fields
    out = _run(test_db, doc_id, {"reviewer_status": "corrected", "document_type": "receipt", "corrected_json": GOOD})
    assert out.effective_type == "receipt" and out.override_type == "receipt"
    _unchanged(test_db, doc_id, "NEEDS_REVIEW")


def test_invalid_override_value_rejected_by_schema():
    with pytest.raises(ValueError):
        ReviewSubmission(reviewer_status="approved", document_type="memo")


@pytest.mark.parametrize(
    "ack",
    [
        {"rule": "required_fields", "reason": "ok"},  # data rule
        {"rule": "nonsense", "reason": "ok"},  # unknown rule
        {"rule": "duplicate", "reason": "ok"},  # not failing
    ],
)
def test_bad_acknowledgements_rejected(test_db, ack):
    doc_id = _doc(test_db)
    with pytest.raises(ValidationAppError) as e:
        _run(test_db, doc_id, {"reviewer_status": "approved", "acknowledgements": [ack]},
             _Validator(failing=["required_fields"]))
    assert "acknowledgements[0].rule" in e.value.fields
    _unchanged(test_db, doc_id, "NEEDS_REVIEW")


def test_empty_reason_rejected_by_schema():
    with pytest.raises(ValueError):
        ReviewSubmission(reviewer_status="approved", acknowledgements=[{"rule": "duplicate", "reason": " "}])


def test_acknowledging_failing_duplicate_is_accepted(test_db):
    doc_id = _doc(test_db)
    out = _run(test_db, doc_id,
               {"reviewer_status": "approved", "acknowledgements": [{"rule": "duplicate", "reason": "resubmitted"}]},
               _Validator(failing=["duplicate"]))
    assert out.failing_rules == ["duplicate"]
    assert out.acknowledgements == [{"rule": "duplicate", "reason": "resubmitted"}]
