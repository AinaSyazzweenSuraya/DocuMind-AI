"""Unit tests for scripts/evaluate.py (task 58.3; Req 16.1-16.3). Temporary directories only."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import evaluate as ev  # noqa: E402

NOW = datetime(2025, 1, 2, 3, 4, 5)


def _add(data: Path, name: str, text: str, fields: dict, doc_type: str = "invoice", label: bool = True) -> None:
    data.mkdir(parents=True, exist_ok=True)
    (data / f"{name}.png").write_bytes(b"png")
    if label:
        (data / f"{name}.json").write_text(
            json.dumps({"document_type": doc_type, "text": text, "fields": fields}), encoding="utf-8"
        )


def _runner(doc: Path) -> ev.PipelineOutput:
    # Perfect for "a", one character wrong and one wrong field for "b".
    if doc.stem == "a":
        return ev.PipelineOutput("hello world", {"total": "10"}, "invoice")
    return ev.PipelineOutput("hellx world", {"total": "99"}, "receipt")


def test_report_content(tmp_path: Path) -> None:
    data, report = tmp_path / "eval", tmp_path / "out" / "evaluation.md"
    _add(data, "a", "hello world", {"total": "10"})
    _add(data, "b", "hello world", {"total": "11"})
    ev.evaluate(data, report, _runner, lambda: NOW)
    text = report.read_text(encoding="utf-8")
    assert "2025-01-02 03:04:05" in text
    assert "Number of documents: 2" in text
    assert "| CER | 0.0455 |" in text  # (0 + 1/11) / 2
    assert "| WER | 0.2500 |" in text  # (0 + 1/2) / 2
    assert "| total | 0.5000 | 0.5000 | 0.5000 | 2 |" in text
    assert "Document type accuracy: 0.5000" in text
    for heading in ("## Dataset layout", "## Ground-truth format", "## Metric definitions",
                    "## How to run", "## Data policy", "## Limitations"):
        assert heading in text
    assert "overwrites this file" in text


def test_report_is_overwritten(tmp_path: Path) -> None:
    data, report = tmp_path / "eval", tmp_path / "evaluation.md"
    report.write_text("previous report", encoding="utf-8")
    _add(data, "a", "hello world", {"total": "10"})
    ev.evaluate(data, report, _runner, lambda: NOW)
    assert "previous report" not in report.read_text(encoding="utf-8")
    assert not list(tmp_path.glob("evaluation.md.*.tmp"))


def _abort_keeps_report(tmp_path: Path, data: Path, match: str) -> None:
    report = tmp_path / "evaluation.md"
    report.write_bytes(b"previous report\n")
    with pytest.raises(ev.EvaluationAbort, match=match):
        ev.evaluate(data, report, _runner, lambda: NOW)
    assert report.read_bytes() == b"previous report\n"


def test_abort_on_missing_directory(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    _abort_keeps_report(tmp_path, missing, "nope")


def test_abort_on_zero_documents(tmp_path: Path) -> None:
    data = tmp_path / "eval"
    data.mkdir()
    _abort_keeps_report(tmp_path, data, "No documents")


def test_abort_on_unlabeled_document(tmp_path: Path) -> None:
    data = tmp_path / "eval"
    _add(data, "a", "x", {})
    _add(data, "lonely", "x", {}, label=False)
    _abort_keeps_report(tmp_path, data, "lonely.png")


def test_main_exit_code_on_abort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(ev, "DEFAULT_DATA_DIR", tmp_path / "missing")
    monkeypatch.setattr(ev, "evaluate", lambda: ev.load_samples(tmp_path / "missing"))
    assert ev.main([]) == 1
    assert "missing" in capsys.readouterr().err


def test_non_schema_metadata_keys_are_excluded_from_field_metrics(tmp_path: Path) -> None:
    data = tmp_path / "eval"
    _add(data, "a", "hello world", {"total": "10"})

    def runner(doc: Path) -> ev.PipelineOutput:
        return ev.PipelineOutput("hello world", {"total": "10", "field_confidence": {"total": 0.9}}, "invoice")

    result = ev.compute_report_data(ev.load_samples(data), runner)
    assert "field_confidence" not in result["fields"]
    assert result["fields"]["total"]["f1"] == 1.0