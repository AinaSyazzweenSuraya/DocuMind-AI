from __future__ import annotations

import pytest

from app.config import Settings
from app.services.ai.agent import REVIEW_REASONS, DocumentState, decide_escalation

T = 0.80


def st(**kw) -> DocumentState:
    base = dict(
        document_id="d",
        status="PROCESSING",
        document_type="invoice",
        classification_confidence=0.95,
        ocr_text="some text",
        extraction_status="succeeded",
    )
    base.update(kw)
    return DocumentState(**base)


def test_clean_state_completes():
    assert decide_escalation(st(), T) == (False, None)


@pytest.mark.parametrize("text", ["", "   \n"])
def test_empty_text(text):
    assert decide_escalation(st(ocr_text=text), T) == (True, "empty_text")


@pytest.mark.parametrize("dt", [None, "unclassified"])
def test_unclassified(dt):
    assert decide_escalation(st(document_type=dt), T) == (True, "unclassified")


def test_low_confidence():
    assert decide_escalation(st(classification_confidence=0.79), T) == (True, "low_confidence")


@pytest.mark.parametrize("es", [None, "invalid", "failed"])
def test_extraction_invalid(es):
    assert decide_escalation(st(extraction_status=es), T) == (True, "extraction_invalid")


def test_validation_failed_flag_and_names():
    assert decide_escalation(st(validation_failed=True), T) == (True, "validation_failed")
    assert decide_escalation(st(validation_failures=("total_sum",)), T) == (True, "validation_failed")


def test_null_confidence_skips_threshold():
    assert decide_escalation(st(classification_confidence=None), 1.0) == (False, None)


@pytest.mark.parametrize(
    "conf,thr,expected",
    [(0.0, 0.0, False), (0.80, 0.80, False), (0.7999, 0.80, True), (1.0, 1.0, False), (0.99, 1.0, True)],
)
def test_threshold_boundaries(conf, thr, expected):
    assert decide_escalation(st(classification_confidence=conf), thr)[0] is expected


def test_precedence_pairs():
    worst = dict(
        ocr_text="",
        document_type=None,
        classification_confidence=0.1,
        extraction_status="failed",
        validation_failed=True,
    )
    order = [
        ("ocr_text", "empty_text"),
        ("document_type", "unclassified"),
        ("classification_confidence", "low_confidence"),
        ("extraction_status", "extraction_invalid"),
        ("validation_failed", "validation_failed"),
    ]
    for i, (_, reason) in enumerate(order):
        kw = {k: v for k, v in worst.items() if k in {o[0] for o in order[i:]}}
        assert decide_escalation(st(**kw), T) == (True, reason)


def test_reason_none_iff_not_escalated():
    for s in (st(), st(ocr_text=""), st(extraction_status=None), st(validation_failed=True)):
        escalate, reason = decide_escalation(s, T)
        assert (reason is None) == (not escalate)
        assert escalate is False or reason in REVIEW_REASONS


def test_default_threshold_setting():
    assert Settings.model_fields["CONFIDENCE_THRESHOLD"].default == 0.80