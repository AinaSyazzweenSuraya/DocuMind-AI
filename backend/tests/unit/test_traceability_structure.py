"""Traceability matrix structure and script helper tests."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_traceability as chk  # noqa: E402
import seed_traceability as seed  # noqa: E402

REQ_SAMPLE = """## Requirements
### Requirement 1: Upload
#### Acceptance Criteria
1. WHEN a user uploads, THE system SHALL accept.
2. IF bad | file, THEN reject.
### Requirement 2: List
#### Acceptance Criteria
1. THE list SHALL be paged.
"""

TASKS_SAMPLE = """### Phase 1: A
    - _Requirements: 1.2, 2.1_
### Phase 2: B
    - _Requirements: 1.1, 1.2_
    - **Validates: Requirements 2.1, 1.1**
"""


def test_every_criterion_is_in_traceability_matrix():
    criteria = seed.parse_criteria(seed.REQUIREMENTS.read_text(encoding="utf-8"))
    assert criteria, "no criteria parsed from requirements.md"
    rows = seed.parse_table(seed.TRACEABILITY.read_text(encoding="utf-8"))
    missing = [cid for cid, _ in criteria if cid not in rows]
    assert not missing, f"criteria missing from docs/traceability.md: {missing}"


def test_parse_criteria():
    assert [c for c, _ in seed.parse_criteria(REQ_SAMPLE)] == ["1.1", "1.2", "2.1"]


def test_parse_phases_earliest_wins():
    assert seed.parse_phases(TASKS_SAMPLE) == {"1.2": 1, "2.1": 1, "1.1": 2}


def test_short_text_truncates_and_escapes_pipe():
    s = seed.short_text("a | b " + "x" * 200)
    assert len(s) <= 80 and "|" not in s and s.endswith("...")


def test_merge_preserves_existing_cells():
    criteria = seed.parse_criteria(REQ_SAMPLE)
    existing = {"1.1": {"Test ids": "backend:tests/a.py::t", "Status": "passing"}}
    rows = seed.build_rows(criteria, seed.parse_phases(TASKS_SAMPLE), existing)
    again = seed.parse_table(seed.render(rows))
    assert again["1.1"]["Test ids"] == "backend:tests/a.py::t"
    assert again["1.1"]["Status"] == "passing"
    assert again["1.2"]["Status"] == seed.DEFAULT_STATUS


def test_unassigned_phase():
    rows = seed.build_rows([("9.9", "x")], {}, {})
    assert rows[0]["Phase"] == seed.UNASSIGNED


def _row(phase, ids):
    return {"Phase": phase, "Test ids": ids}


def test_deferred_rows_are_skipped_until_their_target_phase():
    rows = {
        "1.1": {"Phase": "1", "Test ids": "", "Status": "deferred: phase 2"},
        "1.2": {"Phase": "1", "Test ids": "", "Status": "deferred: phase 1"},
    }
    assert chk.deferred_target("Deferred: Phase 3") == 3
    assert chk.deferred_target("verified") is None
    before = chk.find_problems(rows, 1, set())
    assert [p.split(" ")[0] for p in before] == ["1.2"]  # target not later than owning phase
    assert "must be later" in before[0]
    at_target = chk.find_problems({"1.1": rows["1.1"]}, 2, set())
    assert [p.split(" ")[0] for p in at_target] == ["1.1"]  # needs ids once phase 2 is checked
    assert "no test id" in at_target[0]


def test_find_problems(tmp_path):
    src = tmp_path
    (src / "App.test.tsx").write_text("it('renders title', () => {})")
    collected = {"tests/unit/test_x.py::test_y[1]"}
    rows = {
        "1.1": _row("1", ""),
        "1.2": _row("1", "backend:tests/unit/test_x.py::test_y"),
        "1.3": _row("1", "backend:tests/unit/test_x.py::nope"),
        "1.4": _row("1", "frontend:src/App.test.tsx::renders title"),
        "1.5": _row("1", "frontend:src/App.test.tsx::missing name"),
        "2.1": _row("2", ""),
        "3.1": _row("unassigned", ""),
    }
    problems = chk.find_problems(rows, 1, collected, src)
    assert sorted(p.split(" ")[0] for p in problems) == ["1.1", "1.3", "1.5"]
    assert not any(p.startswith(("2.1", "3.1")) for p in problems)
