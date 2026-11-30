"""Workflow agent stage: the WorkflowAgent Protocol, DocumentState and StageDecision (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, get_args, runtime_checkable


@dataclass(frozen=True)
class DocumentState:
    document_id: str
    status: str
    document_type: str | None = None
    classification_confidence: float | None = None
    ocr_text: str = ""
    extraction_status: str | None = None
    validation_failed: bool = False
    validation_failures: tuple[str, ...] = ()
    index_status: str = "not_indexed"
    # Stages that already ran to a result in this document's pipeline (names of job_service.STAGES).
    completed_stages: tuple[str, ...] = ()


@dataclass(frozen=True)
class StageDecision:
    next_stage: str | None
    reason: str | None = None


@runtime_checkable
class WorkflowAgent(Protocol):
    def next_stage(self, state: DocumentState) -> StageDecision: ...

ReviewReason = Literal["low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed"]
REVIEW_REASONS = frozenset(get_args(ReviewReason))


def decide_escalation(s: DocumentState, threshold: float) -> tuple[bool, ReviewReason | None]:
    """Single escalation decision (Req 14.8). Pure: no I/O.

    Returns (escalate, review_reason); review_reason is None exactly when escalate is False.
    The first matching row wins, so each escalation has exactly one reason (Req 14.9).
    index_status and technical failures are not inputs.
    """
    if not s.ocr_text.strip():
        return (True, "empty_text")
    if s.document_type in (None, "unclassified"):
        return (True, "unclassified")
    if s.classification_confidence is not None and s.classification_confidence < threshold:
        return (True, "low_confidence")
    if s.extraction_status in (None, "invalid", "failed"):
        return (True, "extraction_invalid")
    if s.validation_failed or s.validation_failures:
        return (True, "validation_failed")
    return (False, None)


_CLASSIFICATION_REASONS = frozenset({"empty_text", "unclassified", "low_confidence"})


class SimpleAgent:
    """Rule-based WorkflowAgent (Req 14.1). Pure and instant: it only picks a stage name.

    Stage logic lives in the stage modules (Req 14.7); escalation is ``decide_escalation``.
    Decision table, first match wins (``next_stage=None`` means run the decision step):

    1. preprocessing / ocr not completed          -> that stage
    2. indexing not completed (a stored index_status is ignored: a Retry at indexing re-runs it) -> indexing (regardless of other outcomes; with empty
       text the stage records index_status='failed', and a Retry at indexing re-runs it after a failure)
    3. classification not completed                -> classification (with empty text too: the stage records it)
    4. classification escalates (empty text, unclassified, low confidence) -> None, skip extraction/validation
    5. extraction not completed                    -> extraction (an older record from a previous run is
       superseded, so a Retry / re-extraction at extraction runs it again)
    6. extraction succeeded and validation not completed    -> validation
    7. otherwise                                  -> None (decision step)
    """

    def __init__(self, confidence_threshold: float = 0.80) -> None:
        self.confidence_threshold = confidence_threshold

    def next_stage(self, state: DocumentState) -> StageDecision:
        done = state.completed_stages
        for stage in ("preprocessing", "ocr"):
            if stage not in done:
                return StageDecision(stage)
        # Decisions use completed_stages, not stored outcomes of earlier runs: a Retry resumes at its start
        # stage and runs every stage from there on in pipeline order (job_service.resume_plan, Req 23.10).
        if "indexing" not in done:
            return StageDecision("indexing")
        if "classification" not in done:  # also with empty text: the stage records the empty_text outcome
            return StageDecision("classification")
        if "classification" in done:
            _, reason = decide_escalation(state, self.confidence_threshold)
            if reason in _CLASSIFICATION_REASONS:
                return StageDecision(None, reason)
        if "extraction" not in done:
            return StageDecision("extraction")
        if (
            state.extraction_status not in (None, "invalid", "failed")
            and "validation" not in done
        ):
            return StageDecision("validation")
        return StageDecision(None, None)
