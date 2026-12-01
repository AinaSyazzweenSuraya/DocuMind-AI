"""Evaluation metrics (Req 16.1, design 15.6, Property 38). Pure Python.

CER/WER are Levenshtein distance divided by reference length: unclamped, >= 0.0,
may exceed 1.0. Empty reference: 0.0 when the hypothesis is also empty, otherwise
the distance divided by 1 (the hypothesis length), so it stays finite and > 0.
Field metrics use exact match; None and blank strings count as empty.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence


def levenshtein(a: Sequence[Any], b: Sequence[Any]) -> int:
    """Edit distance (insert, delete, substitute, each cost 1)."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _rate(ref: Sequence[Any], hyp: Sequence[Any]) -> float:
    return levenshtein(ref, hyp) / max(len(ref), 1)


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate."""
    return _rate(reference, hypothesis)


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate; words are whitespace-separated."""
    return _rate(reference.split(), hypothesis.split())


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _div(n: int, d: int) -> float:
    return n / d if d else 0.0


def f1_score(precision: float, recall: float) -> float:
    s = precision + recall
    return 2 * precision * recall / s if s else 0.0


def field_counts(
    predicted: Mapping[str, Any], truth: Mapping[str, Any]
) -> dict[str, dict[str, int]]:
    """Per-field counts for one document: correct, predicted, truth (each 0 or 1)."""
    out: dict[str, dict[str, int]] = {}
    for name in set(predicted) | set(truth):
        p, t = predicted.get(name), truth.get(name)
        pe, te = _is_empty(p), _is_empty(t)
        out[name] = {
            "correct": int(not pe and not te and p == t),
            "predicted": int(not pe),
            "truth": int(not te),
        }
    return out


def field_prf(correct: int, predicted: int, truth: int) -> dict[str, float | int]:
    precision = _div(correct, predicted)
    recall = _div(correct, truth)
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1_score(precision, recall),
        "support": truth,
    }


def aggregate_field_metrics(
    pairs: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]],
) -> dict[str, dict[str, float | int]]:
    """Per-field precision/recall/F1 and support (ground-truth non-empty count)
    summed over (predicted, truth) document pairs."""
    totals: dict[str, dict[str, int]] = {}
    for predicted, truth in pairs:
        for name, c in field_counts(predicted, truth).items():
            t = totals.setdefault(name, {"correct": 0, "predicted": 0, "truth": 0})
            for k, v in c.items():
                t[k] += v
    return {n: field_prf(t["correct"], t["predicted"], t["truth"]) for n, t in sorted(totals.items())}


def field_metrics(
    predicted: Mapping[str, Any], truth: Mapping[str, Any]
) -> dict[str, dict[str, float | int]]:
    """Per-field metrics for a single document."""
    return aggregate_field_metrics([(predicted, truth)])
