"""Property 17: the outcome of POST /api/documents/{id}/review is a deterministic function of its inputs
(Req 8.3 - 8.14). A scripted Validator fixes which rules fail, so the oracle below can state the expected
status code, stored rows and final status for every generated (document state, body, failing rules) triple.
"""
import atexit
import copy
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import Settings
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from app.repositories import validation_results_repo
from app.services.ai.validate import ValidationRuleResult
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

ALL_STATUSES = ["PENDING", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"]
TYPES = ["invoice", "receipt", "contract"]
CURRENT_TYPES = TYPES + ["unclassified"]
REASONS = ["low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed"]
RULES = ["required_fields", "date_validity", "duplicate"]
GOOD = {
    "invoice": {"invoice_number": "INV-1", "invoice_date": "2024-01-31", "vendor_name": "Acme",
                "total_amount": "10.00", "currency": "USD"},
    "receipt": {"merchant_name": "Shop", "document_number": "R1", "transaction_date": "2024-01-02",
                "total_amount": "5.00"},
    "contract": {"parties": ["A", "B"], "effective_date": "2024-01-01"},
}
CORRECTED_VARIANT = {"invoice": {"vendor_name": "Other"}, "receipt": {"merchant_name": "Other"},
                     "contract": {"key_terms": ["t"]}}


class _Scripted:
    """Deterministic Validator: the failing set is whatever the test says."""

    def __init__(self):
        self.failing: set[str] = set()

    def validate(self, document_id, document_type, data):
        return [ValidationRuleResult(r, r not in self.failing, "bad" if r in self.failing else None) for r in RULES]


class _Store:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.fail = False

    def set_document_type(self, document_id, document_type):
        self.calls.append((document_id, document_type))
        if self.fail:
            raise RuntimeError("down")


_env = {}


def _ctx():
    if not _env:
        tmp = tempfile.TemporaryDirectory()
        data_dir = Path(tmp.name).resolve()
        db = new_test_db()
        app = create_app(
            Settings(
                _env_file=None, DATABASE_URL="sqlite:///:memory:", OLLAMA_BASE_URL="http://localhost:11434",
                OLLAMA_MODEL="m", EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173",
                QDRANT_LOCAL_PATH=data_dir / "q", DATA_DIR=data_dir, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
            )
        )
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        validator, store = _Scripted(), _Store()
        app.state.session_factory = db.session_factory
        app.state.stages = None
        app.state.validator = validator
        app.state.vector_store = store

        def close():
            client.__exit__(None, None, None)
            db.engine.dispose()
            tmp.cleanup()

        atexit.register(close)
        _env.update(client=client, factory=db.session_factory, validator=validator, store=store)
    return _env["client"], _env["factory"], _env["validator"], _env["store"]


def _new_doc(factory, status, doc_type, reason, has_extraction):
    doc_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    with factory() as s:
        s.add(Document(
            id=doc_id, original_filename="a.pdf", file_path=f"{doc_id}/a.pdf", file_hash=doc_id,
            mime_type="application/pdf", file_size=10, page_count=1, status=status, document_type=doc_type,
            classification_confidence=None if doc_type == "unclassified" else 0.9,
            failed_stage="ocr" if status == "FAILED" else None,
            last_error="boom" if status == "FAILED" else None,
            review_reason=reason if status == "NEEDS_REVIEW" else None,
            uploaded_at=now, updated_at=now,
        ))
        s.flush()
        if has_extraction and doc_type in TYPES:
            s.add(ExtractionRecord(
                id=str(uuid.uuid4()), document_id=doc_id, document_type=doc_type,
                extracted_json=copy.deepcopy(GOOD[doc_type]), extraction_model="m", extraction_status="succeeded",
            ))
        validation_results_repo.replace_for_document(
            s, doc_id, [{"validation_rule": "required_fields", "result": "pass", "details": ""}]
        )
        s.commit()
    return doc_id


def _snapshot(factory, doc_id):
    with factory() as s:
        d = s.get(Document, doc_id)
        ext = [e.extracted_json for e in s.query(ExtractionRecord).filter_by(document_id=doc_id).all()]
        vr = sorted(
            (v.validation_rule, v.result, v.details or "")
            for v in s.query(ValidationResult).filter_by(document_id=doc_id).all()
        )
        return {
            "status": d.status, "type": d.document_type, "conf": d.classification_confidence,
            "reason": d.review_reason, "ext": ext, "vr": vr,
            "reviews": s.query(ReviewRecord).filter_by(document_id=doc_id).count(),
            "audit": s.query(AuditLog).filter_by(document_id=doc_id).count(),
        }


@st.composite
def _scenarios(draw):
    status = draw(st.sampled_from(ALL_STATUSES + ["NEEDS_REVIEW"] * 6))  # weight the reviewable state
    current = draw(st.sampled_from(CURRENT_TYPES))
    has_extraction = draw(st.booleans())
    reason = draw(st.sampled_from(REASONS))
    failing = draw(st.sets(st.sampled_from(RULES)))
    reviewer_status = draw(st.sampled_from(["approved", "corrected", "approved", "corrected", "bogus"]))
    override = draw(st.sampled_from([None, None, *TYPES]))
    effective = override or current
    corrected_kind = draw(st.sampled_from(["none", "valid", "variant", "invalid"]))
    acks = draw(st.lists(
        st.tuples(
            st.sampled_from(["duplicate", "duplicate", "required_fields", "bogus_rule"]),
            st.sampled_from(["resubmitted", "known copy", "", "   "]),
        ),
        max_size=3,
    ))
    return dict(
        status=status, current=current, has_extraction=has_extraction, reason=reason, failing=failing,
        reviewer_status=reviewer_status, override=override, effective=effective, corrected_kind=corrected_kind,
        acks=acks,
    )


def _body(sc):
    body = {"reviewer_status": sc["reviewer_status"]}
    if sc["override"] is not None:
        body["document_type"] = sc["override"]
    kind, eff = sc["corrected_kind"], sc["effective"]
    if kind == "valid" and eff in TYPES:
        body["corrected_json"] = copy.deepcopy(GOOD[eff])
    elif kind == "variant" and eff in TYPES:
        body["corrected_json"] = {**GOOD[eff], **CORRECTED_VARIANT[eff]}
    elif kind == "invalid":
        body["corrected_json"] = {}
    elif kind in ("valid", "variant"):  # no type to build against: send something present but invalid
        body["corrected_json"] = {"x": 1}
    if sc["acks"]:
        body["acknowledgements"] = [{"rule": r, "reason": why} for r, why in sc["acks"]]
    return body


def _oracle(sc):
    """Expected (http status, error field prefix or None, final status). Mirrors the check order of design 7.4."""
    if sc["status"] != "NEEDS_REVIEW":
        return 409, None
    if sc["reviewer_status"] == "bogus":
        return 422, "reviewer_status"
    if any(not why.strip() for _, why in sc["acks"]):
        return 422, "acknowledgements"
    unclassified = sc["current"] == "unclassified"
    if sc["override"] is not None and not unclassified:
        return 422, "document_type"
    if sc["override"] is None and unclassified:
        return 422, "document_type"
    body = _body(sc)
    if "corrected_json" not in body:
        if unclassified or not sc["has_extraction"]:
            return 422, "corrected_json"
    elif body["corrected_json"] in ({}, {"x": 1}):
        return 422, "corrected_json"
    for i, (rule, _) in enumerate(sc["acks"]):
        if rule != "duplicate" or rule not in sc["failing"]:
            return 422, f"acknowledgements[{i}]"
    return 200, None


def _norm(resp):
    """Response with per-row identifiers and timestamps removed, for comparing two identical submissions."""
    data = resp.json()
    if resp.status_code == 200:
        data = {k: v for k, v in data.items() if k not in ("id", "document_id", "reviewed_at")}
    elif resp.status_code == 409:
        data = {"error": {**data["error"]}}
    return resp.status_code, data


# Feature: documind-ai, Property 17: Review submission outcome is a deterministic function of its inputs
# **Validates: Requirements 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.12, 8.13, 8.14**
@settings(max_examples=100, deadline=None)
@given(sc=_scenarios(), store_fails=st.booleans())
def test_review_submission_outcome_is_a_deterministic_function_of_its_inputs(sc, store_fails):
    client, factory, validator, store = _ctx()
    validator.failing = set(sc["failing"])
    store.fail, store.calls = store_fails, []
    body = _body(sc)
    expected_code, field_prefix = _oracle(sc)

    ids = [_new_doc(factory, sc["status"], sc["current"], sc["reason"], sc["has_extraction"]) for _ in range(2)]
    before = [_snapshot(factory, i) for i in ids]
    responses = [client.post(f"/api/documents/{i}/review", json=body) for i in ids]

    # Same inputs, same outcome (the second document is an identical copy).
    assert _norm(responses[0]) == _norm(responses[1])
    after = [_snapshot(factory, i) for i in ids]
    assert after[0] == after[1]

    resp, doc_id, b, a = responses[0], ids[0], before[0], after[0]
    assert resp.status_code == expected_code, resp.text

    if expected_code != 200:
        # Rejected: nothing stored, nothing changed, vector store untouched (Req 8.4-8.7, 8.13, 8.14).
        assert a == b
        assert store.calls == []
        err = resp.json()["error"]
        if expected_code == 409:
            assert err["code"] == "CONFLICT" and sc["status"] in err["message"]
        else:
            assert err["code"] == "VALIDATION_ERROR"
            assert any(f.startswith(field_prefix) for f in err["fields"]), err["fields"]
        return

    out = resp.json()
    acked = {r for r, _ in sc["acks"]}  # the oracle guarantees these are all a failing "duplicate"
    remaining = sorted(sc["failing"] - acked)
    assert sorted(f["validation_rule"] for f in out["remaining_failures"]) == remaining
    assert out["reviewer_status"] == sc["reviewer_status"] and out["id"]
    expected_status = "NEEDS_REVIEW" if remaining else "APPROVED"
    assert out["status"] == expected_status and a["status"] == expected_status

    # One review row; validation results replaced by the re-run; extracted_json untouched (Req 8.10).
    assert a["reviews"] == 1
    assert a["ext"] == b["ext"]
    assert a["vr"] == sorted((r, "fail" if r in sc["failing"] else "pass", "bad" if r in sc["failing"] else "")
                             for r in RULES)
    with factory() as s:
        rec = s.query(ReviewRecord).filter_by(document_id=doc_id).one()
        assert rec.reviewer_status == sc["reviewer_status"]
        assert rec.acknowledgements == [{"rule": r, "reason": why} for r, why in sc["acks"]]
        assert rec.corrected_json == body.get("corrected_json")
        assert rec.document_type_override == sc["override"]
        assert s.get(Document, doc_id).review_reason == b["reason"]  # retained either way (Req 8.8)

    # Override: type set, confidence cleared, vector store told best effort (Req 8.11).
    if sc["override"] is not None:
        assert a["type"] == sc["override"] and a["conf"] is None
        assert store.calls == [(doc_id, sc["override"]), (ids[1], sc["override"])]
    else:
        assert a["type"] == b["type"] and a["conf"] == b["conf"]
        assert store.calls == []
