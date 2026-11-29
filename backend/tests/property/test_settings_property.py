"""Property 58: settings defaults, overrides and invalid values (Req 24.1, 24.3, 24.5, 24.6, 23.1)."""
import os
from contextlib import contextmanager

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.config import Settings, format_settings_error

pytestmark = pytest.mark.property

REQUIRED = {
    "DATABASE_URL": "sqlite:///./data/documind.db",
    "OLLAMA_BASE_URL": "http://localhost:11434",
    "OLLAMA_MODEL": "qwen3:4b-instruct",
    "EMBEDDING_MODEL": "some-embedder",
    "CORS_ALLOWED_ORIGINS": "http://localhost:5173",
    "QDRANT_LOCAL_PATH": "./data/qdrant",
}

pos_int = st.integers(min_value=1, max_value=10**6)
pos_float = st.floats(min_value=0.01, max_value=10**4, allow_nan=False, allow_infinity=False)
unit_float = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)
bad_number = st.sampled_from(["abc", "0", "-1", "-7", "", "nan"])

# name -> (default, valid-value strategy, invalid-text strategy)
SETTINGS = {
    "MAX_UPLOAD_MB": (25, pos_int, bad_number),
    "MAX_PDF_PAGES": (100, pos_int, bad_number),
    "MAX_CONCURRENT_JOBS": (1, pos_int, bad_number),
    "MAX_QUEUED_JOBS": (20, pos_int, bad_number),
    "MIN_FREE_DISK_GB": (5.0, pos_float, bad_number),
    "MIN_TOTAL_RAM_GB": (8.0, pos_float, bad_number),
    "OCR_MAX_SIDE_PX": (2600, pos_int, bad_number),
    "CHUNK_MAX_CHARS": (500, pos_int, bad_number),
    "CHAT_TIMEOUT_S": (60, pos_int, bad_number),
    "CONFIDENCE_THRESHOLD": (0.80, unit_float, st.sampled_from(["1.01", "-0.01", "2", "abc", "nan"])),
    "REMOTE_MODE": (
        False,
        st.sampled_from([True, False]),
        st.sampled_from(["maybe", "1", "yes", "on", "0", "2"]),
    ),
}


@contextmanager
def isolated_env(**overrides):
    """Environment holding only the required variables plus the overrides; restored afterwards."""
    saved = dict(os.environ)
    try:
        for name in list(Settings.model_fields) + ["WORKER_CONCURRENCY"]:
            os.environ.pop(name, None)
        os.environ.update(REQUIRED)
        os.environ.update({k: v for k, v in overrides.items() if v is not None})
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def _load() -> Settings:
    return Settings(_env_file=None)


def _env_text(value) -> str:
    return str(value).lower() if isinstance(value, bool) else repr(value)


# Feature: documind-ai, Property 58: Every setting has its documented default, accepts an override, and rejects an invalid value
@pytest.mark.parametrize("name", sorted(SETTINGS))
@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_setting_default_override_and_invalid(name, data):
    default, valid, invalid = SETTINGS[name]
    value = data.draw(valid, label="valid")
    bad = data.draw(invalid, label="invalid")

    # Unset: the default, and the variable is not reported missing.
    with isolated_env():
        assert getattr(_load(), name) == default

    # Valid override is used as given.
    extra = {"API_AUTH_TOKEN": "t" * 16} if name == "REMOTE_MODE" else {}  # Req 15.11 cross-check
    with isolated_env(**{name: _env_text(value)}, **extra):
        got = getattr(_load(), name)
        assert got == value
        assert type(got) is type(default)

    # Invalid value stops startup naming the variable and the value.
    with isolated_env(**{name: bad}):
        with pytest.raises(ValidationError) as ei:
            _load()
        text = format_settings_error(ei.value)
        assert f"{name}:" in text
        assert f"(value: {bad!r})" in text
        assert "required but not set" not in text
