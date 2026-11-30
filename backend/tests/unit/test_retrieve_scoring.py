"""Unit tests for the retrieval scoring functions (task 40.1, Req 10.3)."""

import pytest

from app.services.ai.retrieve import (
    hybrid_scores,
    keyword_scores,
    rank_scores,
    semantic_score,
)


def test_semantic_rescale_and_clamp():
    assert semantic_score(1.0) == 1.0
    assert semantic_score(-1.0) == 0.0
    assert semantic_score(0.0) == 0.5
    assert semantic_score(1.5) == 1.0
    assert semantic_score(-3.0) == 0.0


def test_keyword_min_max_flips_bm25():
    out = keyword_scores({("a", 0): -4.0, ("a", 1): -2.0, ("b", 0): -1.0})
    assert out == {("a", 0): 1.0, ("a", 1): pytest.approx(1 / 3), ("b", 0): 0.0}


def test_keyword_equal_and_single_are_one():
    assert keyword_scores({("a", 0): -2.0, ("a", 1): -2.0}) == {("a", 0): 1.0, ("a", 1): 1.0}
    assert keyword_scores({("a", 0): -0.3}) == {("a", 0): 1.0}
    assert keyword_scores({}) == {}


def test_hybrid_absent_component_is_zero_and_merges_by_identity():
    out = hybrid_scores({("a", 0): 1.0, ("a", 1): 0.4}, {("a", 0): 0.8, ("b", 0): 0.6})
    assert out == {("a", 0): pytest.approx(0.9), ("a", 1): pytest.approx(0.2), ("b", 0): pytest.approx(0.3)}


def test_rank_ties_and_top_k_deterministic():
    scores = {("b", 0): 0.5, ("a", 2): 0.5, ("a", 1): 0.5, ("c", 0): 0.9}
    expected = [("c", 0), ("a", 1), ("a", 2), ("b", 0)]
    assert [k for k, _ in rank_scores(scores)] == expected
    assert [k for k, _ in rank_scores(dict(reversed(list(scores.items()))))] == expected
    assert len(rank_scores({("d", i): 1.0 for i in range(30)})) == 10