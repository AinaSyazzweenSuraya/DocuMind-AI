"""Unit tests for SimpleAgent.next_stage (task 50.1, Req 14.1, 14.7)."""
from __future__ import annotations

import time

import pytest

from app.services.ai.agent import DocumentState, SimpleAgent, WorkflowAgent

A = SimpleAgent(0.80)


def st(**kw) -> DocumentState:
    base = dict(document_id="d", status="PROCESSING")
    base.update(kw)
    return DocumentState(**base)


OCR = ("preprocessing", "ocr")


@pytest.mark.parametrize(
    "state, stage, reason",
    [
        (st(), "preprocessing", None),
        (st(completed_stages=("preprocessing",)), "ocr", None),
        (st(ocr_text="hi", completed_stages=OCR), "indexing", None),
        # indexing first even when classification already ran and escalates
        (st(ocr_text="hi", completed_stages=(*OCR, "classification"), document_type="unclassified"), "indexing", None),
        (st(ocr_text="hi", index_status="indexed", completed_stages=(*OCR, "indexing")), "classification", None),
        (st(ocr_text="hi", index_status="failed", completed_stages=(*OCR, "indexing")), "classification", None),
        (st(ocr_text="", completed_stages=OCR), "indexing", None),
        (st(ocr_text="", index_status="failed", completed_stages=(*OCR, "indexing")), "classification", None),
        (st(ocr_text="", index_status="failed", completed_stages=(*OCR, "indexing", "classification")), None, "empty_text"),
        (st(ocr_text="hi", index_status="indexed", document_type="unclassified",
            classification_confidence=0.9, completed_stages=(*OCR, "indexing", "classification")), None, "unclassified"),
        (st(ocr_text="hi", index_status="indexed", document_type="invoice",
            classification_confidence=0.5, completed_stages=(*OCR, "indexing", "classification")), None, "low_confidence"),
        (st(ocr_text="hi", index_status="indexed", document_type="invoice",
            classification_confidence=0.9, completed_stages=(*OCR, "indexing", "classification")), "extraction", None),
        (st(ocr_text="hi", index_status="indexed", document_type="invoice", classification_confidence=0.9,
            extraction_status="succeeded", completed_stages=(*OCR, "indexing", "classification", "extraction")), "validation", None),
        (st(ocr_text="hi", index_status="indexed", document_type="invoice", classification_confidence=0.9,
            extraction_status="invalid", completed_stages=(*OCR, "indexing", "classification", "extraction")), None, None),
        (st(ocr_text="hi", index_status="indexed", document_type="invoice", classification_confidence=0.9,
            extraction_status="succeeded",
            completed_stages=(*OCR, "indexing", "classification", "extraction", "validation")), None, None),
    ],
)
def test_next_stage_table(state, stage, reason):
    t0 = time.monotonic()
    d = A.next_stage(state)
    assert time.monotonic() - t0 < 2.0
    assert (d.next_stage, d.reason) == (stage, reason)


def test_is_workflow_agent():
    assert isinstance(A, WorkflowAgent)
