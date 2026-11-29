import pytest

from app.services.status_service import TRANSITIONS, Status, can_transition

EXPECTED = {
    ("PENDING", "PROCESSING"),
    ("PROCESSING", "COMPLETED"),
    ("PROCESSING", "FAILED"),
    ("PROCESSING", "NEEDS_REVIEW"),
    ("NEEDS_REVIEW", "APPROVED"),
    ("NEEDS_REVIEW", "PROCESSING"),
    ("NEEDS_REVIEW", "FAILED"),
    ("FAILED", "PROCESSING"),
    ("COMPLETED", "PROCESSING"),
    ("COMPLETED", "NEEDS_REVIEW"),
    ("APPROVED", "PROCESSING"),
}


def test_table_equals_expected_edges():
    edges = {(a.value, b.value) for a, targets in TRANSITIONS.items() for b in targets}
    assert edges == EXPECTED
    assert len(edges) == 11


def test_can_transition_matches_table_for_all_pairs():
    for a in Status:
        for b in Status:
            assert can_transition(a, b) == ((a.value, b.value) in EXPECTED)


@pytest.mark.parametrize("s", list(Status))
def test_self_transitions_rejected(s):
    assert can_transition(s, s) is False


@pytest.mark.parametrize("old", ["ocr_failed", "reviewed", "indexed", "escalated"])
def test_former_values_not_members(old):
    assert old not in {s.value for s in Status}
    assert old.upper() not in {s.value for s in Status}
    assert can_transition(old, "PROCESSING") is False
    assert can_transition("PENDING", old) is False


def test_six_uppercase_statuses():
    assert {s.value for s in Status} == {"PENDING", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"}
