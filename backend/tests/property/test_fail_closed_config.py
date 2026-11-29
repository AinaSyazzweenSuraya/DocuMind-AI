"""Property 36: startup fails closed on missing or invalid required configuration."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app import config
from app.config import Settings, format_settings_error, load_settings_or_exit

pytestmark = pytest.mark.property

REQUIRED = (
    "DATABASE_URL",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "EMBEDDING_MODEL",
    "CORS_ALLOWED_ORIGINS",
)
PLACEHOLDER_FILL = {"OLLAMA_MODEL": "qwen3:4b-instruct"}
ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def _valid_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip()
    for key, value in PLACEHOLDER_FILL.items():
        env[key] = value
    # Exactly one Qdrant mode (the example sets the local path and leaves the URL empty).
    env["QDRANT_URL"] = ""
    return env


VALID_ENV = _valid_env()
SECRET_FIELDS = set(Settings.model_fields)


@st.composite
def _breakage(draw):
    names = draw(st.lists(st.sampled_from(REQUIRED), min_size=1, unique=True))
    modes = {n: draw(st.sampled_from(["remove", "blank"])) for n in names}
    blanks = {n: draw(st.sampled_from(["", " ", "   ", "\t", " \t "])) for n in names}
    suffix = draw(st.text(alphabet="0123456789abcdef", min_size=8, max_size=16))
    return modes, blanks, suffix


# Feature: documind-ai, Property 36: Startup fails closed on missing or invalid required configuration
# **Validates: Requirements 18.5, 18.7, 1.11, 24.2**
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(breakage=_breakage())
def test_startup_fails_closed_on_missing_required(breakage, monkeypatch, capsys):
    modes, blanks, suffix = breakage
    token = f"tok-secret-{suffix}"
    removed = set(modes)

    env = dict(VALID_ENV)
    env["API_AUTH_TOKEN"] = token
    for name, mode in modes.items():
        if mode == "remove":
            env.pop(name)
        else:
            env[name] = blanks[name]

    with tempfile.TemporaryDirectory() as tmp, monkeypatch.context() as mp:
        for key in SECRET_FIELDS:
            mp.delenv(key, raising=False)
        for key, value in env.items():
            mp.setenv(key, value)
        mp.chdir(tmp)  # no stray .env is picked up
        config.get_settings.cache_clear()

        with pytest.raises(ValidationError) as info:
            Settings(_env_file=None)
        message = format_settings_error(info.value)
        for name in removed:
            assert name in message
        assert token not in message

        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_info:
            load_settings_or_exit()
        assert exit_info.value.code not in (0, None)
        captured = capsys.readouterr()
        assert token not in captured.out + captured.err
        for name in removed:
            assert name in captured.err

        # No default is substituted: nothing was cached as a valid Settings.
        assert config.get_settings.cache_info().currsize == 0
        config.get_settings.cache_clear()
    assert os.environ.get("API_AUTH_TOKEN") != token
