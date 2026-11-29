"""Unit tests for backend/.env.example and app.core.offline (task 4.2; Req 18.5, 18.8, 24.2)."""
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core.offline import OFFLINE_ENV_DEFAULTS, apply_offline_env

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
EXAMPLE = BACKEND / ".env.example"

DECIDED = [
    "MAX_UPLOAD_MB", "MAX_PDF_PAGES", "MAX_CONCURRENT_JOBS", "MAX_QUEUED_JOBS", "MIN_FREE_DISK_GB",
    "MIN_TOTAL_RAM_GB", "OCR_MAX_SIDE_PX", "CHUNK_MAX_CHARS", "CHAT_TIMEOUT_S",
    "CONFIDENCE_THRESHOLD", "REMOTE_MODE", "STUCK_JOB_S",
]


def parse_example() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line)
        if m:
            values[m.group(1)] = m.group(2).strip()
    return values


def test_every_settings_field_is_listed():
    assert set(Settings.model_fields) <= set(parse_example())


def test_decided_example_values_equal_defaults(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)
    example = parse_example()
    loaded = Settings(_env_file=None, **{k: example[k] for k in Settings.model_fields})
    defaults = Settings(
        _env_file=None,
        DATABASE_URL="x",
        OLLAMA_BASE_URL="x",
        OLLAMA_MODEL="x",
        EMBEDDING_MODEL="x",
        CORS_ALLOWED_ORIGINS="http://a",
        QDRANT_LOCAL_PATH="x",
    )
    for name in DECIDED:
        assert getattr(loaded, name) == getattr(defaults, name), name
    assert example["CHUNK_MAX_CHARS"] == "500"


def test_only_placeholders_for_required_and_secrets():
    example = parse_example()
    assert example["OLLAMA_MODEL"] == "<set-from-docs/spikes/model-tag.md>"
    assert example["API_AUTH_TOKEN"] == ""
    assert example["QDRANT_URL"] == ""


def test_offline_flags_listed_and_match_helper():
    example = parse_example()
    for name, value in OFFLINE_ENV_DEFAULTS.items():
        assert example[name] == value, name


def test_paddle_flag_equals_spike_record():
    spike = (REPO / "docs" / "spikes" / "paddleocr-connectivity.md").read_text(encoding="utf-8")
    assert "`PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`" in spike
    assert OFFLINE_ENV_DEFAULTS["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] == "True"


def test_no_root_env_example():
    assert not (REPO / ".env.example").exists()


@pytest.fixture
def clean_env(monkeypatch):
    for name in OFFLINE_ENV_DEFAULTS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_apply_sets_every_flag_when_offline(clean_env):
    apply_offline_env(SimpleNamespace(OFFLINE_MODE=True))
    for name, value in OFFLINE_ENV_DEFAULTS.items():
        assert os.environ[name] == value


def test_apply_does_not_override_explicit_values(clean_env):
    for name in OFFLINE_ENV_DEFAULTS:
        clean_env.setenv(name, "explicit")
    apply_offline_env(SimpleNamespace(OFFLINE_MODE=True))
    for name in OFFLINE_ENV_DEFAULTS:
        assert os.environ[name] == "explicit"


def test_apply_does_nothing_when_not_offline(clean_env):
    apply_offline_env(SimpleNamespace(OFFLINE_MODE=False))
    for name in OFFLINE_ENV_DEFAULTS:
        assert name not in os.environ
