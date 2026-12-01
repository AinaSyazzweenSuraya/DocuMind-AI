import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import metrics as m  # noqa: E402


def test_cer_known_pairs():
    assert m.cer("kitten", "sitting") == pytest.approx(3 / 6)
    assert m.cer("abc", "abc") == 0.0


def test_wer_known_pairs():
    assert m.wer("the cat sat", "the  dog sat") == pytest.approx(1 / 3)
    assert m.wer("a b", "a b") == 0.0


def test_empty_inputs():
    assert m.cer("", "") == 0.0
    assert m.wer("", "  ") == 0.0
    assert m.cer("", "abc") == 3.0
    assert m.wer("", "a b") == 2.0
    assert m.cer("abc", "") == 1.0


def test_values_above_one():
    assert m.cer("ab", "xxxxxx") == pytest.approx(3.0)
    assert m.wer("a", "b c d") == pytest.approx(3.0)


def test_field_metrics_single_document():
    r = m.field_metrics(
        {"a": "1", "b": "x", "c": "", "d": "z"},
        {"a": "1", "b": "y", "c": "q", "e": None},
    )
    assert r["a"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0, "support": 1}
    assert r["b"]["precision"] == 0.0 and r["b"]["f1"] == 0.0
    assert r["c"]["precision"] == 0.0 and r["c"]["recall"] == 0.0
    assert r["d"]["recall"] == 0.0 and r["d"]["support"] == 0
    assert r["e"] == {"precision": 0.0, "recall": 0.0, "f1": 0.0, "support": 0}


def test_field_metrics_aggregate():
    pairs = [({"a": "1"}, {"a": "1"}), ({"a": "2"}, {"a": "3"}), ({}, {"a": "4"})]
    r = m.aggregate_field_metrics(pairs)["a"]
    assert r["precision"] == pytest.approx(0.5)
    assert r["recall"] == pytest.approx(1 / 3)
    assert r["f1"] == pytest.approx(0.4)
    assert r["support"] == 3
    assert m.aggregate_field_metrics([]) == {}
