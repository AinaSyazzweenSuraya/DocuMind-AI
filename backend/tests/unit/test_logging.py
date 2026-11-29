import json

from app.core.logging import configure_logging, log_event


def _lines(capsys):
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def test_output_is_valid_json_with_expected_keys(capsys):
    configure_logging("INFO")
    log_event("document.uploaded", document_id=3, file_size=10)
    (rec,) = _lines(capsys)
    assert rec["event"] == "document.uploaded"
    assert rec["level"] == "info"
    assert rec["logger"] == "documind"
    assert rec["timestamp"].endswith("+00:00")
    assert rec["fields"] == {"document_id": 3, "file_size": 10}


def test_chunk_text_never_emitted(capsys):
    configure_logging("DEBUG")
    log_event("x", chunk_text="SECRET-CONTENT", question="SECRET-Q", document_id=1)
    out = capsys.readouterr().out
    assert "SECRET" not in out
    assert json.loads(out)["fields"]["chunk_text"] == "<redacted>"


def test_nested_redaction(capsys):
    configure_logging("INFO")
    log_event("x", detail={"answer": "SECRET", "ok": 1, "inner": [{"prompt": "SECRET"}]})
    out = capsys.readouterr().out
    assert "SECRET" not in out
    d = json.loads(out)["fields"]["detail"]
    assert d["answer"] == "<redacted>" and d["ok"] == 1
    assert d["inner"][0]["prompt"] == "<redacted>"


def test_level_filtering_and_idempotent(capsys):
    configure_logging("WARNING")
    configure_logging("WARNING")
    log_event("quiet", level="info")
    log_event("loud", level="error")
    recs = _lines(capsys)
    assert [r["event"] for r in recs] == ["loud"]
    assert recs[0]["level"] == "error"
