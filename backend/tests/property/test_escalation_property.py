"""Property 16: the escalation decision function (design 7.3)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.services.ai.agent import REVIEW_REASONS, DocumentState, decide_escalation

pytestmark = pytest.mark.property

_thresholds = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
_confidence = st.one_of(st.none(), st.floats(min_value=0.0, max_value=1.0, allow_nan=False))
_states = st.builds(
    DocumentState,
    document_id=st.just("d1"),
    status=st.sampled_from(["PROCESSING", "COMPLETED", "NEEDS_REVIEW"]),
    document_type=st.sampled_from([None, "unclassified", "invoice", "resume", "contract"]),
    classification_confidence=_confidence,
    ocr_text=st.sampled_from(["", "  \n\t", "hello world"]),
    extraction_status=st.sampled_from([None, "succeeded", "invalid", "failed"]),
    validation_failed=st.booleans(),
    validation_failures=st.sampled_from([(), ("rule",)]),
    index_status=st.sampled_from(["not_indexed", "indexed", "failed"]),
)


def _expected(s: DocumentState, t: float):
    if not s.ocr_text.strip():
        return True, "empty_text"
    if s.document_type is None or s.document_type == "unclassified":
        return True, "unclassified"
    if s.classification_confidence is not None and s.classification_confidence < t:
        return True, "low_confidence"
    if s.extraction_status is None or s.extraction_status in ("invalid", "failed"):
        return True, "extraction_invalid"
    if s.validation_failed or s.validation_failures:
        return True, "validation_failed"
    return False, None


# Feature: documind-ai, Property 16: The escalation decision function is the single source of the review decision and its reason
# **Validates: Requirements 7.6, 14.3, 14.4, 14.8, 14.9, 14.13**
@settings(max_examples=100, deadline=None)
@given(s=_states, t=_thresholds)
def test_escalation_decision_first_matching_row_wins(s: DocumentState, t: float) -> None:
    escalate, reason = decide_escalation(s, t)
    assert (escalate, reason) == _expected(s, t)
    assert (reason is None) == (escalate is False)
    if escalate:
        assert reason in REVIEW_REASONS
    # index_status never affects the decision
    other = "indexed" if s.index_status != "indexed" else "failed"
    assert decide_escalation(DocumentState(**{**s.__dict__, "index_status": other}), t) == (escalate, reason)


def test_only_status_service_writes_document_status() -> None:
    app_dir = Path(__file__).resolve().parents[2] / "app"
    pattern = re.compile(r"\.values\([^)]*\bstatus\s*=|\bDocument\.status\s*=(?!=)|\bdoc(?:ument)?\.status\s*=(?!=)")
    offenders = [
        str(p.relative_to(app_dir))
        for p in app_dir.rglob("*.py")
        if p.name != "status_service.py" and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []
