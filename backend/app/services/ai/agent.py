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
