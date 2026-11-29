"""StatusTransitionService (task 11.2): compare-and-set, side effects, audit rows (design 7.3)."""
import json

import pytest
from sqlalchemy import text

from app.core import logging as app_logging
from app.core.errors import ConflictError
from app.repositories import audit_log_repo, documents_repo
from app.services.status_service import InvalidTransitionError, Status, StatusTransitionService

svc = StatusTransitionService()


def _doc(s, status="PENDING", n=1, **cols):
    d = documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
        mime_type="application/pdf", file_size=1,
    )
    sets = {"status": status, **cols}
    s.execute(
        text("UPDATE documents SET " + ", ".join(f"{k}=:{k}" for k in sets) + " WHERE id=:id"), {**sets, "id": d.id}
    )
    s.commit()
    s.refresh(d)
    return d


def _audit(s, d):
    return audit_log_repo.list_for_document(s, d.id)


def test_accepted_change_writes_one_audit_row(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        out = svc.transition(s, d.id, Status.PROCESSING, actor="worker", reason="claim", job_id=None)
        s.commit()
        assert out.status == "PROCESSING"
        rows = _audit(s, d)
        assert len(rows) == 1
        assert (rows[0].previous_state, rows[0].new_state, rows[0].actor) == ("PENDING", "PROCESSING", "worker")


def test_rejected_change_writes_nothing_logs_and_raises_409(test_db, capsys):
    app_logging.configure_logging()
    with test_db.session_factory() as s:
        d = _doc(s, "COMPLETED")
        with pytest.raises(InvalidTransitionError) as ei:
            svc.transition(s, d.id, Status.APPROVED, actor="a")
        assert isinstance(ei.value, ConflictError) and ei.value.status == 409
        assert "COMPLETED" in ei.value.message
        s.rollback()
        s.refresh(d)
        assert d.status == "COMPLETED"
        assert _audit(s, d) == []
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    ev = next(e for e in logged if e["event"] == "status.transition_rejected")
    assert ev["fields"]["document_id"] == d.id
    assert ev["fields"]["current"] == "COMPLETED" and ev["fields"]["target"] == "APPROVED"


@pytest.mark.parametrize("kw", [{}, {"failed_stage": "ocr"}, {"last_error": "boom"}])
def test_failed_requires_stage_and_error(test_db, kw):
    with test_db.session_factory() as s:
        d = _doc(s, "PROCESSING")
        with pytest.raises(ValueError):
            svc.transition(s, d.id, Status.FAILED, actor="a", **kw)
        assert _audit(s, d) == []


@pytest.mark.parametrize("rr", [None, "", "ocr_failed", "reviewed"])
def test_needs_review_requires_valid_reason(test_db, rr):
    with test_db.session_factory() as s:
        d = _doc(s, "PROCESSING")
        with pytest.raises(ValueError):
            svc.transition(s, d.id, Status.NEEDS_REVIEW, actor="a", review_reason=rr)
        assert _audit(s, d) == []


def test_failed_side_effects_and_audit(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "PROCESSING")
        out = svc.transition(s, d.id, "FAILED", actor="w", failed_stage="ocr", last_error="boom")
        assert (out.failed_stage, out.last_error, out.review_reason) == ("ocr", "boom", None)
        row = _audit(s, d)[0]
        assert row.failed_stage == "ocr" and row.review_reason is None


def test_needs_review_side_effects_and_audit(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "PROCESSING")
        out = svc.transition(s, d.id, Status.NEEDS_REVIEW, actor="w", review_reason="low_confidence")
        assert (out.review_reason, out.escalated, out.failed_stage, out.last_error) == ("low_confidence", 1, None, None)
        row = _audit(s, d)[0]
        assert row.review_reason == "low_confidence" and row.failed_stage is None


def test_completed_clears_all_three(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "PROCESSING")
        out = svc.transition(s, d.id, Status.COMPLETED, actor="w")
        assert (out.failed_stage, out.last_error, out.review_reason) == (None, None, None)


def test_failed_to_processing_clears_and_audit_keeps_values(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "FAILED", failed_stage="ocr", last_error="boom")
        out = svc.transition(s, d.id, Status.PROCESSING, actor="api", details={"x": 1})
        assert (out.failed_stage, out.last_error, out.review_reason, out.escalated) == (None, None, None, 0)
        det = _audit(s, d)[0].details
        assert det["cleared"] == {"failed_stage": "ocr", "last_error": "boom"} and det["x"] == 1


def test_needs_review_to_processing_keeps_reason_in_audit(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "NEEDS_REVIEW", review_reason="empty_text", escalated=1)
        out = svc.transition(s, d.id, Status.PROCESSING, actor="api")
        assert (out.review_reason, out.escalated) == (None, 0)
        assert _audit(s, d)[0].details["cleared"]["review_reason"] == "empty_text"


def test_approved_retains_review_reason_and_escalated(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "NEEDS_REVIEW", review_reason="unclassified", escalated=1)
        out = svc.transition(s, d.id, Status.APPROVED, actor="reviewer")
        assert (out.status, out.review_reason, out.escalated) == ("APPROVED", "unclassified", 1)


def test_updated_at_always_changes(test_db, monkeypatch):
    from datetime import timedelta

    from app.services import status_service

    with test_db.session_factory() as s:
        d = _doc(s)
        before = d.updated_at
        # Deterministic clock: the write happens strictly after the stored value (no dependence on clock resolution).
        monkeypatch.setattr(status_service, "_utcnow", lambda: before + timedelta(seconds=1))
        out = svc.transition(s, d.id, Status.PROCESSING, actor="w")
        assert out.updated_at > before


def test_lost_compare_and_set_is_rejected(test_db):
    with test_db.session_factory() as s:
        d = _doc(s, "PROCESSING")
        real = s.execute
        state = {"raced": False}

        def racing(stmt, *a, **k):
            if not state["raced"] and str(stmt).startswith("UPDATE documents"):
                state["raced"] = True
                real(text("UPDATE documents SET status='FAILED', failed_stage='ocr', last_error='x' WHERE id=:i"),
                     {"i": d.id})
            return real(stmt, *a, **k)

        s.execute = racing  # type: ignore[method-assign]
        with pytest.raises(InvalidTransitionError):
            svc.transition(s, d.id, Status.COMPLETED, actor="w")
        s.execute = real  # type: ignore[method-assign]
        assert _audit(s, d) == []
        assert s.execute(text("SELECT status FROM documents WHERE id=:i"), {"i": d.id}).scalar() == "FAILED"
