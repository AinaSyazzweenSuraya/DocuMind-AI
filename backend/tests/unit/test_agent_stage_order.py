"""Agent-driven stage order equals the previous fixed resume_plan (task 50.3; Req 14.1, 23.10)."""
from __future__ import annotations

import pytest

from app.services import job_service
from app.services.ai.agent import DocumentState, SimpleAgent

_FULL = dict(document_type="invoice", classification_confidence=0.95, extraction_status="valid")


def _agent_order(start_stage: str) -> list[str]:
    agent = SimpleAgent(0.8)
    order = job_service.PIPELINE_ORDER
    done = list(order[: order.index(start_stage)])
    ran: list[str] = []
    while True:
        # The state a successful document has once the stages in `done` have run.
        state = DocumentState(
            document_id="d", status="PROCESSING", ocr_text="hello",
            index_status="indexed" if "indexing" in done else "not_indexed",
            document_type=_FULL["document_type"] if "classification" in done else None,
            classification_confidence=0.95 if "classification" in done else None,
            extraction_status="valid" if "extraction" in done else None,
            completed_stages=tuple(done),
        )
        stage = agent.next_stage(state).next_stage
        if stage is None:
            return ran
        ran.append(stage)
        done.append(stage)


@pytest.mark.parametrize("start_stage", job_service.PIPELINE_ORDER)
def test_agent_stage_order_equals_resume_plan(start_stage):
    assert _agent_order(start_stage) == job_service.resume_plan(start_stage)[:-1]


def test_retry_at_indexing_runs_indexing_even_if_already_indexed():
    agent = SimpleAgent(0.8)
    state = DocumentState(
        document_id="d", status="PROCESSING", ocr_text="hello", index_status="indexed",
        completed_stages=("preprocessing", "ocr"),
    )
    assert agent.next_stage(state).next_stage == "indexing"