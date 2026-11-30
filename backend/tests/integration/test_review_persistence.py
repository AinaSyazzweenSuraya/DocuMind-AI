"""Review persistence and approval decision (task 32.3; Req 8.3, 8.8, 8.9, 8.10, 8.11, 8.12)."""
from sqlalchemy import text

from app.models.document import Document
from app.models.review_record import ReviewRecord
from app.repositories import extraction_records_repo, validation_results_repo
from app.schemas.review import ReviewSubmission
from app.services import review_service
from app.services.status_service import StatusTransitionService
from tests.integration.test_review_validation import GOOD, _Validator, _doc


class _Store:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def set_document_type(self, document_id, document_type):
        self.calls.append((document_id, document_type))
        if self.fail:
            raise RuntimeError("down")


def _submit(db, doc_id, body, validator=None, store=None):
    with db.session_factory() as s:
        return review_service.submit_review(
            s, doc_id, ReviewSubmission(**body), validator or _Validator(), StatusTransitionService(),
            vector_store=store,
        )


def _raw_extracted(db, doc_id):
    with db.session_factory() as s:
        return s.execute(
            text("select extracted_json from extraction_records where document_id=:d"), {"d": doc_id}
        ).scalars().all()


def test_approved_with_acknowledged_duplicate(test_db):
    doc_id = _doc(test_db)
    before = _raw_extracted(test_db, doc_id)
    out = _submit(test_db, doc_id, {
        "reviewer_status": "approved",
        "acknowledgements": [{"rule": "duplicate", "reason": "resubmitted"}],
    }, _Validator(failing=["duplicate"]))
    assert out.status == "APPROVED" and out.remaining_failures == []
    with test_db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert d.status == "APPROVED" and d.review_reason == "unclassified"
        rec = s.query(ReviewRecord).one()
        assert rec.reviewer_status == "approved" and rec.acknowledgements == [
            {"rule": "duplicate", "reason": "resubmitted"}]
        rows = validation_results_repo.list_by_document(s, doc_id)
        assert {r.validation_rule: r.result for r in rows} == {"required_fields": "pass", "duplicate": "fail"}
    assert _raw_extracted(test_db, doc_id) == before


def test_remaining_failures_keep_needs_review_and_corrected_json_stored(test_db):
    doc_id = _doc(test_db)
    before = _raw_extracted(test_db, doc_id)
    corrected = {**GOOD, "merchant_name": "Other"}
    out = _submit(test_db, doc_id, {"reviewer_status": "corrected", "corrected_json": corrected},
                  _Validator(failing=["required_fields"]))
    assert out.status == "NEEDS_REVIEW" and [r.rule_name for r in out.remaining_failures] == ["required_fields"]
    with test_db.session_factory() as s:
        assert s.get(Document, doc_id).status == "NEEDS_REVIEW"
        assert s.query(ReviewRecord).one().corrected_json == corrected
        assert extraction_records_repo.latest(s, doc_id).extracted_json == GOOD
    assert _raw_extracted(test_db, doc_id) == before


def test_unclassified_override_sets_type_clears_confidence_and_updates_store(test_db):
    doc_id = _doc(test_db, doc_type="unclassified", extracted=None)
    store = _Store(fail=True)  # failure is logged, not raised
    out = _submit(test_db, doc_id, {"reviewer_status": "corrected", "document_type": "receipt",
                                    "corrected_json": GOOD}, store=store)
    assert out.status == "APPROVED" and out.document_type == "receipt"
    assert store.calls == [(doc_id, "receipt")]
    with test_db.session_factory() as s:
        d = s.get(Document, doc_id)
        assert d.document_type == "receipt" and d.classification_confidence is None
        assert s.query(ReviewRecord).one().document_type_override == "receipt"
