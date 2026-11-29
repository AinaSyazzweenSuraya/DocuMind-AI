"""docs/architecture.md Transition_Table equals the TRANSITIONS constant (task 11.5; Req 14.10, 16.4)."""
from __future__ import annotations

from pathlib import Path

from app.services.status_service import TRANSITIONS, Status

DOC = Path(__file__).resolve().parents[3] / "docs" / "architecture.md"


def _parse_doc_table() -> dict[Status, frozenset[Status]]:
    lines = DOC.read_text(encoding="utf-8").splitlines()
    start = lines.index("## Transition_Table")
    parsed: dict[Status, frozenset[Status]] = {}
    in_table = False
    for line in lines[start + 1:]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if cells[0] == "From":
                in_table = True
                continue
            if not in_table or set(cells[0]) <= set("-: "):
                continue
            parsed[Status(cells[0])] = frozenset(Status(t.strip()) for t in cells[1].split(","))
        elif in_table:
            break
    return parsed


def test_docs_transition_table_equals_code() -> None:
    assert _parse_doc_table() == dict(TRANSITIONS)


def test_docs_table_has_no_self_transitions() -> None:
    assert all(src not in targets for src, targets in _parse_doc_table().items())
