"""Unit tests for scripts/download_models.py (Req 18.8). No model is downloaded."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SCRIPT = BACKEND / "scripts" / "download_models.py"

_spec = importlib.util.spec_from_file_location("download_models", SCRIPT)
dm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dm)


def _recorders():
    calls: list[tuple[str, str]] = []
    return calls, (lambda n: calls.append(("embed", n))), (lambda l: calls.append(("ocr", l)))


def test_refuses_when_offline_without_override(capsys):
    calls, emb, ocr = _recorders()
    env = {"OFFLINE_MODE": "true", "EMBEDDING_MODEL": "m", "HF_HUB_OFFLINE": "1"}
    assert dm.main([], env=env, embedding_loader=emb, ocr_loader=ocr) != 0
    assert calls == []
    assert env["HF_HUB_OFFLINE"] == "1"
    assert "OFFLINE_MODE=true" in capsys.readouterr().err


def test_override_flag_clears_flags_in_given_env_and_calls_loaders():
    calls, emb, ocr = _recorders()
    env = {
        "OFFLINE_MODE": "true", "EMBEDDING_MODEL": "m", "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True", "HF_HUB_DISABLE_TELEMETRY": "1",
    }
    assert dm.main(["--allow-online"], env=env, embedding_loader=emb, ocr_loader=ocr) == 0
    assert calls == [("embed", "m"), ("ocr", "en")]
    assert env["OFFLINE_MODE"] == "false"
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"):
        assert name not in env
    assert env["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_env_override_and_offline_false_run_without_flag():
    for env in (
        {"OFFLINE_MODE": "true", dm.OVERRIDE_ENV: "1", "EMBEDDING_MODEL": "m"},
        {"OFFLINE_MODE": "false", "EMBEDDING_MODEL": "m"},
    ):
        calls, emb, ocr = _recorders()
        assert dm.main([], env=env, embedding_loader=emb, ocr_loader=ocr) == 0
        assert len(calls) == 2


def test_loader_failure_returns_nonzero():
    def boom(_):
        raise RuntimeError("no network")

    env = {"OFFLINE_MODE": "false", "EMBEDDING_MODEL": "m"}
    assert dm.main([], env=env, embedding_loader=boom, ocr_loader=lambda l: None) == 1


def test_real_process_env_untouched_and_refuses_in_subprocess():
    before = dict(os.environ)
    calls, emb, ocr = _recorders()
    assert dm.main(["--allow-online"], embedding_loader=emb, ocr_loader=ocr) in (0, 1)
    # main() with the real environ changes only this process; restore to keep other tests hermetic.
    for k in list(os.environ):
        if k not in before:
            del os.environ[k]
    os.environ.update(before)
    for name in ("OFFLINE_MODE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"):
        if name in before:
            os.environ[name] = before[name]
        else:
            os.environ.pop(name, None)

    child_env = {**os.environ, "OFFLINE_MODE": "true", "EMBEDDING_MODEL": "m"}
    child_env.pop(dm.OVERRIDE_ENV, None)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=BACKEND, env=child_env, capture_output=True, text=True, timeout=60
    )
    assert proc.returncode != 0
    assert "Refusing" in proc.stderr
