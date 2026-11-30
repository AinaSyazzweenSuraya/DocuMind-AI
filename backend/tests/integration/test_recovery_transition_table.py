"""Task 51.5: every transition used by the recovery scenarios is a member of the Transition_Table.

Design 23 rows are mapped to the scenario tests of tasks 16.19, 26.3, 32.8 and 39.8. The scenario modules are
re-run in-process with fakes while every ``audit_log`` insert is captured (``document_type_override`` entries
are not transitions). **Validates: Requirements 23.14, 14.10, 14.12**
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import pytest
from sqlalchemy import event

from app.models.audit_log import AuditLog
from app.services.status_service import TRANSITIONS, Status
from tests.unit.test_transition_docs import _parse_doc_table

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
DESIGN = ROOT / ".kiro" / "specs" / "documind-ai" / "design.md"
PHASES = {p: HERE / f"test_recovery_scenarios_{p}.py" for p in ("phase2", "phase3", "phase4", "phase5")}

# design 23 row id -> (phase module, scenario test function name prefix)
ROW_SCENARIOS: dict[str, list[tuple[str, str]]] = {
    "1a": [("phase2", "test_1a_")],
    "1b": [("phase2", "test_1b_")],
    "2": [("phase3", "test_2_")],
    "3a": [("phase3", "test_3a_")],
    "3b": [("phase3", "test_3b_"), ("phase4", "test_3b_")],
    "4a": [("phase2", "test_4a_")],
    "4b": [("phase2", "test_4b_")],
    "5": [("phase5", "test_5_")],
    "6": [("phase2", "test_6_")],
    "7a": [("phase2", "test_7a_")],
    "7b": [("phase2", "test_7b_")],
    "8": [("phase2", "test_8_")],
    "9": [("phase2", "test_9_"), ("phase3", "test_9_"), ("phase4", "test_9_")],
}


class _Capture:
    """pytest plugin: records outcome per test and every audit_log transition inserted while it runs."""

    def __init__(self) -> None:
        self.current: str | None = None
        self.outcomes: dict[str, str] = {}
        self.names: dict[str, tuple[str, str]] = {}  # nodeid -> (file stem, function name)
        self.transitions: dict[str, list[tuple[str, str]]] = defaultdict(list)

    def pytest_collection_modifyitems(self, items):
        for it in items:
            self.names[it.nodeid] = (Path(str(it.path)).stem, it.originalname or it.name)

    def pytest_runtest_setup(self, item):
        self.current = item.nodeid

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            self.outcomes[report.nodeid] = report.outcome

    def on_insert(self, _mapper, _conn, row):
        if (row.details or {}).get("event") == "document_type_override":
            return
        self.transitions[self.current].append((row.previous_state, row.new_state))


@pytest.fixture(scope="module")
def captured() -> _Capture:
    cap = _Capture()
    event.listen(AuditLog, "after_insert", cap.on_insert)
    try:
        args = [str(p) for p in PHASES.values()] + ["-q", "-p", "no:cacheprovider", "--no-header", "-x", "-o", "addopts="]
        code = pytest.main(args, plugins=[cap])
    finally:
        event.remove(AuditLog, "after_insert", cap.on_insert)
    cap.exit_code = code  # type: ignore[attr-defined]
    return cap


def _design_row_ids() -> list[str]:
    text = DESIGN.read_text(encoding="utf-8")
    start = text.index("| # | Scenario | Resulting status and fields | Transition(s) used | User recovery |")
    ids = []
    for line in text[start:].splitlines()[2:]:
        m = re.match(r"\|\s*(\w+)\s*\|", line)
        if not m:
            break
        ids.append(m.group(1))
    return ids


def test_design_23_rows_are_the_ones_mapped() -> None:
    assert _design_row_ids() == list(ROW_SCENARIOS)


@pytest.mark.parametrize("row", list(ROW_SCENARIOS))
def test_every_row_has_scenario_test_that_passes_with_valid_transitions(captured: _Capture, row: str) -> None:
    node_ids = [
        nid for nid, (stem, fn) in captured.names.items()
        if any(stem == f"test_recovery_scenarios_{ph}" and fn.startswith(pref) for ph, pref in ROW_SCENARIOS[row])
    ]
    # every (phase, prefix) pair of the row has at least one scenario test
    for ph, pref in ROW_SCENARIOS[row]:
        assert any(
            stem == f"test_recovery_scenarios_{ph}" and fn.startswith(pref) for stem, fn in captured.names.values()
        ), f"design 23 row {row}: no scenario test {pref}* in {ph}"
    for nid in node_ids:
        assert captured.outcomes.get(nid) == "passed", (row, nid, captured.outcomes.get(nid))
        for prev, new in captured.transitions.get(nid, []):
            assert Status(new) in TRANSITIONS[Status(prev)], (row, nid, prev, new)
            assert new != Status.PENDING.value, (row, nid, prev, new)
            assert (prev, new) != (Status.PENDING.value, Status.FAILED.value), (row, nid)


def test_scenarios_exercised_some_transitions_and_all_are_table_members(captured: _Capture) -> None:
    all_edges = {e for edges in captured.transitions.values() for e in edges}
    assert (Status.PROCESSING.value, Status.FAILED.value) in all_edges
    assert (Status.FAILED.value, Status.PROCESSING.value) in all_edges
    assert (Status.PROCESSING.value, Status.NEEDS_REVIEW.value) in all_edges
    for prev, new in all_edges:
        assert Status(new) in TRANSITIONS[Status(prev)]
        assert new != "PENDING"
        assert (prev, new) != ("PENDING", "FAILED")
    assert captured.exit_code == 0  # type: ignore[attr-defined]


def test_docs_transition_table_still_equals_transitions() -> None:
    assert _parse_doc_table() == dict(TRANSITIONS)
    assert all(Status.PENDING not in targets for targets in TRANSITIONS.values())
    assert Status.FAILED not in TRANSITIONS[Status.PENDING]
