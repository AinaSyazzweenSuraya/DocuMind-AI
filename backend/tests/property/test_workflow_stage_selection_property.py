"""Property 27 (task 50.5): stage selection and indexing independence follow document state."""
from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.ai.agent import DocumentState, SimpleAgent, decide_escalation
from app.services.job_service import DECIDE, PIPELINE_ORDER, resume_plan

pytestmark = pytest.mark.property

THRESHOLD = 0.80
_CLASSIFICATION_REASONS = {"empty_text", "unclassified", "low_confidence"}
_agent = SimpleAgent(THRESHOLD)

_states = st.builds(
    DocumentState,
    document_id=st.just("d1"),
    status=st.sampled_from(["processing", "needs_review", "completed"]),
    document_type=st.sampled_from([None, "unclassified", "invoice", "receipt"]),
    classification_confidence=st.one_of(st.none(), st.floats(0.0, 1.0)),
    ocr_text=st.sampled_from(["", "  \n", "some text"]),
    extraction_status=st.sampled_from([None, "invalid", "failed", "valid", "partial"]),
    validation_failed=st.booleans(),
    validation_failures=st.sampled_from([(), ("amount",)]),
    index_status=st.sampled_from(["not_indexed", "indexed", "failed"]),
    completed_stages=st.lists(st.sampled_from(PIPELINE_ORDER), unique=True).map(tuple),
)


def _run_to_end(state: DocumentState) -> list[str]:
    ran: list[str] = []
    for _ in range(len(PIPELINE_ORDER) + 1):
        d = _agent.next_stage(state)
        if d.next_stage is None:
            return ran
        ran.append(d.next_stage)
        state = dataclasses.replace(state, completed_stages=(*state.completed_stages, d.next_stage))
    raise AssertionError(f"did not terminate: {ran}")


@settings(max_examples=200)
@given(_states)
def test_next_stage_is_pure_and_never_returns_completed_stage(state):
    """**Validates: Requirements 14.1, 14.7**"""
    before = dataclasses.replace(state)
    d1, d2 = _agent.next_stage(state), _agent.next_stage(state)
    assert d1 == d2 and state == before
    assert d1.next_stage is None or (d1.next_stage in PIPELINE_ORDER and d1.next_stage not in state.completed_stages)


@settings(max_examples=200)
@given(_states)
def test_indexing_chosen_right_after_ocr_regardless_of_other_outcomes(state):
    """**Validates: Requirements 14.2, 14.7**"""
    done = set(state.completed_stages)
    d = _agent.next_stage(state)
    if {"preprocessing", "ocr"} <= done and "indexing" not in done:
        assert d.next_stage == "indexing"
    if not {"preprocessing", "ocr"} <= done:
        assert d.next_stage in ("preprocessing", "ocr")
    # Classification/validation outcomes never change the pick while indexing is pending.
    if d.next_stage == "indexing":
        other = dataclasses.replace(state, document_type="unclassified", classification_confidence=0.0,
                                    validation_failed=True, extraction_status="failed", ocr_text="x")
        assert _agent.next_stage(other).next_stage == "indexing"


@settings(max_examples=200)
@given(_states)
def test_extraction_validation_skipped_for_unclassified_low_confidence_or_empty(state):
    """**Validates: Requirements 14.1, 14.7**"""
    d = _agent.next_stage(state)
    done = set(state.completed_stages)
    _, reason = decide_escalation(state, THRESHOLD)
    if d.next_stage in ("extraction", "validation"):
        assert "classification" in done and reason not in _CLASSIFICATION_REASONS
    if d.next_stage == "validation":
        assert state.extraction_status not in (None, "invalid", "failed")
    if d.next_stage is None and d.reason is not None:
        assert d.reason == reason and reason in _CLASSIFICATION_REASONS
        assert "classification" in done and "indexing" in done
    if d.next_stage is None and d.reason is None:
        assert {"preprocessing", "ocr", "indexing", "classification", "extraction"} <= done


@settings(max_examples=200)
@given(_states)
def test_repeated_application_terminates_in_pipeline_order(state):
    """**Validates: Requirements 14.1, 14.2, 14.7**"""
    ran = _run_to_end(state)
    assert len(ran) <= len(PIPELINE_ORDER) and len(set(ran)) == len(ran)
    assert not set(ran) & set(state.completed_stages)
    idx = [PIPELINE_ORDER.index(s) for s in ran]
    assert idx == sorted(idx)
    if ran:
        # Consistent with resume_plan: a run from its first stage is a subsequence of that plan.
        plan = resume_plan(ran[0])
        assert plan[-1] == DECIDE and set(ran) <= set(plan[:-1])
    if {"preprocessing", "ocr"} <= set(state.completed_stages) or "indexing" in ran:
        # indexing always happens before classification/extraction/validation
        for later in ("classification", "extraction", "validation"):
            if later in ran and "indexing" in ran:
                assert ran.index("indexing") < ran.index(later)
