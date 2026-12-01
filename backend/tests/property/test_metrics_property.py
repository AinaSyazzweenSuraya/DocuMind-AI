"""Property 38 (task 58.2): OCR and extraction evaluation metrics are computed correctly.

**Validates: Requirements 16.1**
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import metrics as m  # noqa: E402

pytestmark = pytest.mark.property

_text = st.text(alphabet="abc \n", max_size=12)
_seq = st.text(alphabet="abc", max_size=10)
_vals = st.one_of(st.none(), st.sampled_from(["", "  ", "x", "y", "z"]))
_FIELDS = ["f1", "f2", "f3", "f4"]
_doc = st.dictionaries(st.sampled_from(_FIELDS), _vals)
_pairs = st.lists(st.tuples(_doc, _doc), max_size=6)


def _ref_lev(a, b):
    """Naive full-matrix reference implementation."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    return d[-1][-1]


@given(_seq, _seq, _seq)
def test_levenshtein_is_a_metric(a, b, c):
    d = m.levenshtein
    assert d(a, b) == _ref_lev(a, b)
    assert d(a, a) == 0
    assert d(a, b) == d(b, a)
    assert (d(a, b) == 0) == (a == b)
    assert d(a, c) <= d(a, b) + d(b, c)
    assert abs(len(a) - len(b)) <= d(a, b) <= max(len(a), len(b))


@given(_text, _text)
def test_cer_wer_definitions(ref, hyp):
    c, w = m.cer(ref, hyp), m.wer(ref, hyp)
    assert c >= 0.0 and w >= 0.0
    assert c == _ref_lev(ref, hyp) / max(len(ref), 1)
    assert w == _ref_lev(ref.split(), hyp.split()) / max(len(ref.split()), 1)
    assert (c == 0.0) == (ref == hyp)
    assert (w == 0.0) == (ref.split() == hyp.split())


@given(st.text(alphabet="abc", min_size=1, max_size=5), st.text(alphabet="abc", min_size=1, max_size=5))
def test_cer_wer_can_exceed_one(ref, extra):
    hyp = extra * 3 + ref + "d" * (len(ref) + 1)
    assert m.cer(ref, hyp) > 1.0
    assert m.wer(ref, "w " * (len(ref.split()) + 2)) > 1.0


@given(st.floats(0, 1), st.floats(0, 1))
def test_f1_is_harmonic_mean(p, r):
    f = m.f1_score(p, r)
    assert 0.0 <= f <= 1.0 + 1e-12
    if p + r > 0:
        assert f == pytest.approx(2 * p * r / (p + r))
    else:
        assert f == 0.0


@given(_pairs)
def test_aggregate_counts_and_prf(pairs):
    agg = m.aggregate_field_metrics(pairs)

    def empty(v):
        return v is None or (isinstance(v, str) and v.strip() == "")

    names = {n for p, t in pairs for n in set(p) | set(t)}
    assert set(agg) == names
    for n in names:
        correct = pred = truth = 0
        for p, t in pairs:
            pv, tv = p.get(n), t.get(n)
            pred += not empty(pv)
            truth += not empty(tv)
            correct += (not empty(pv) and not empty(tv) and pv == tv)
        r = agg[n]
        assert r["support"] == truth
        for k in ("precision", "recall", "f1"):
            assert 0.0 <= r[k] <= 1.0
        assert r["precision"] == (correct / pred if pred else 0.0)
        assert r["recall"] == (correct / truth if truth else 0.0)
        assert r["f1"] == pytest.approx(m.f1_score(r["precision"], r["recall"]))
        # per-document counts sum to totals
        summed = {"correct": 0, "predicted": 0, "truth": 0}
        for p, t in pairs:
            for k, v in m.field_counts(p, t).get(n, {}).items():
                summed[k] += v
        assert summed == {"correct": correct, "predicted": pred, "truth": truth}


@given(_doc)
def test_perfect_prediction_scores_one_for_nonempty_truth(truth):
    res = m.field_metrics(dict(truth), truth)
    for n, r in res.items():
        if r["support"] > 0:
            assert r["precision"] == r["recall"] == r["f1"] == 1.0
        else:
            assert r["f1"] == 0.0
