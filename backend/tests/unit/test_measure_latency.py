import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import measure_latency as ml  # noqa: E402


def test_percentile_nearest_rank():
    data = list(range(1, 101))
    assert ml.percentile(data, 95) == 95
    assert ml.percentile(data, 100) == 100
    assert ml.percentile([3.0, 1.0, 2.0], 50) == 2.0
    assert ml.percentile([7.0], 95) == 7.0
    assert ml.percentile(list(range(1, 21)), 95) == 19


def test_percentile_rejects_bad_input():
    with pytest.raises(ValueError):
        ml.percentile([], 95)
    with pytest.raises(ValueError):
        ml.percentile([1.0], 0)


def _report(health, docs):
    return ml.format_report(
        when=dt.datetime(2025, 1, 2, 3, 4),
        specs={"OS": "TestOS"},
        base_url="http://x",
        document="a.pdf",
        health_load=health,
        documents_load=docs,
        single={"upload": 0.1, "search": 5.0, "delete": None},
    )


def test_report_formatting_and_verdicts():
    text = _report([0.01] * 19 + [2.0], [0.5] * 20)
    assert text.startswith("## Run 2025-01-02 03:04")
    assert "- OS: TestOS" in text
    # nearest-rank p95 of 20 samples is the 19th value (0.01 s = 10.0 ms), so health passes
    assert "| GET /api/health | 20 | 10.0 | 10.0 | 10.0 | 2000.0 | 1 s | PASS |" in text
    assert "| Search (hybrid) | 5000.0 | 3 s | FAIL |" in text
    assert "| Delete document | - | 30 s | not measured |" in text


def test_append_report_keeps_earlier_content(tmp_path):
    out = tmp_path / "docs" / "performance.md"
    ml.append_report(out, "## Run one\n")
    ml.append_report(out, "## Run two\n")
    content = out.read_text(encoding="utf-8")
    assert content.startswith("# Performance record")
    assert content.index("## Run one") < content.index("## Run two")
