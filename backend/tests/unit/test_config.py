"""Unit tests for app.config (design 3.3, Req 18.7, 24.3, 24.6)."""
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import config
from app.config import Settings, format_settings_error, get_settings, load_settings_or_exit

REQUIRED = {
    "DATABASE_URL": "sqlite:///./data/documind.db",
    "OLLAMA_BASE_URL": "http://localhost:11434",
    "OLLAMA_MODEL": "qwen3:4b-instruct",
    "EMBEDDING_MODEL": "some-embedder",
    "CORS_ALLOWED_ORIGINS": "http://localhost:5173",
}
QDRANT = {"QDRANT_LOCAL_PATH": "./data/qdrant"}


@pytest.fixture
def env(monkeypatch):
    """Hermetic environment: no setting variable is inherited; a valid minimal set is applied."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("WORKER_CONCURRENCY", raising=False)
    for k, v in {**REQUIRED, **QDRANT}.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


def make(**_) -> Settings:
    return Settings(_env_file=None)


def error_text(env_fn=make) -> str:
    with pytest.raises(ValidationError) as ei:
        env_fn()
    return format_settings_error(ei.value)


# (name, default, valid override string, expected override value)
POSITIVE = [
    ("MAX_UPLOAD_MB", 25, "50", 50),
    ("MAX_PDF_PAGES", 100, "10", 10),
    ("MIN_FREE_DISK_GB", 5.0, "2.5", 2.5),
    ("MIN_TOTAL_RAM_GB", 8.0, "16", 16.0),
    ("MAX_QUEUED_JOBS", 20, "3", 3),
    ("MAX_CONCURRENT_JOBS", 1, "2", 2),
    ("OCR_MAX_SIDE_PX", 2600, "2000", 2000),
    ("CHUNK_MAX_CHARS", 500, "800", 800),
    ("CHAT_TIMEOUT_S", 60, "90", 90),
    ("OCR_PAGE_TIMEOUT_S", 30, "45", 45),
    ("CLASSIFY_TIMEOUT_S", 60, "61", 61),
    ("EXTRACT_TIMEOUT_S", 120, "130", 130),
    ("INDEX_TIMEOUT_S", 120, "130", 130),
    ("JOB_BUDGET_S", 600, "900", 900),
    ("STAGE_MAX_RETRIES", 3, "5", 5),
    ("STUCK_JOB_S", 120, "300", 300),
    ("VECTOR_TIMEOUT_S", 5, "9", 9),
    ("HEALTH_PROBE_TIMEOUT_S", 2.0, "1.5", 1.5),
    ("SQLITE_BUSY_TIMEOUT_MS", 5000, "100", 100),
]


@pytest.mark.parametrize("name,default,_o,_e", POSITIVE)
def test_numeric_default(env, name, default, _o, _e):
    assert getattr(make(), name) == default


@pytest.mark.parametrize("name,_d,override,expected", POSITIVE)
def test_numeric_override(env, name, _d, override, expected):
    env.setenv(name, override)
    assert getattr(make(), name) == expected


@pytest.mark.parametrize("bad", ["abc", "0", "-1", ""])
@pytest.mark.parametrize("name", [p[0] for p in POSITIVE])
def test_numeric_invalid_names_variable_and_value(env, name, bad):
    env.setenv(name, bad)
    text = error_text()
    assert name in text
    assert repr(bad) in text


def test_integer_settings_reject_fractions(env):
    env.setenv("MAX_UPLOAD_MB", "2.5")
    assert "MAX_UPLOAD_MB" in error_text()


def test_confidence_default_and_override(env):
    assert make().CONFIDENCE_THRESHOLD == 0.80
    for raw, val in [("0", 0.0), ("0.5", 0.5), ("1", 1.0), ("1.00", 1.0)]:
        env.setenv("CONFIDENCE_THRESHOLD", raw)
        assert make().CONFIDENCE_THRESHOLD == val


@pytest.mark.parametrize("bad", ["1.01", "-0.01", "abc", "nan"])
def test_confidence_invalid(env, bad):
    env.setenv("CONFIDENCE_THRESHOLD", bad)
    text = error_text()
    assert "CONFIDENCE_THRESHOLD" in text and repr(bad) in text


def test_remote_mode_default_false(env):
    assert make().REMOTE_MODE is False


@pytest.mark.parametrize("raw,expected", [("false", False), ("FALSE", False), (" False ", False)])
def test_remote_mode_false_forms(env, raw, expected):
    env.setenv("REMOTE_MODE", raw)
    assert make().REMOTE_MODE is expected


@pytest.mark.parametrize("raw", ["true", "TRUE", "True"])
def test_remote_mode_true_forms_with_token(env, raw):
    env.setenv("REMOTE_MODE", raw)
    env.setenv("API_AUTH_TOKEN", "s3cret")
    assert make().REMOTE_MODE is True


@pytest.mark.parametrize("bad", ["maybe", "1", "0", "yes", "no", "on", "off", ""])
def test_remote_mode_invalid(env, bad):
    env.setenv("REMOTE_MODE", bad)
    text = error_text()
    assert "REMOTE_MODE" in text and repr(bad) in text


@pytest.mark.parametrize("name", list(REQUIRED))
@pytest.mark.parametrize("how", ["missing", "empty", "blank"])
def test_required_variable_missing_or_empty_is_named(env, name, how):
    if how == "missing":
        env.delenv(name)
    else:
        env.setenv(name, "" if how == "empty" else "   ")
    assert name in error_text()


def test_required_missing_never_echoes_other_values(env):
    env.delenv("DATABASE_URL")
    env.setenv("API_AUTH_TOKEN", "topsecret-token")
    assert "topsecret-token" not in error_text()


def test_remote_mode_requires_token(env):
    env.setenv("REMOTE_MODE", "true")
    text = error_text()
    assert "API_AUTH_TOKEN" in text and "REMOTE_MODE" in text


def test_empty_token_means_none(env):
    env.setenv("API_AUTH_TOKEN", "")
    assert make().API_AUTH_TOKEN is None
    env.setenv("REMOTE_MODE", "true")
    assert "API_AUTH_TOKEN" in error_text()


def test_token_value_never_printed(env):
    env.setenv("API_AUTH_TOKEN", "topsecret-token")
    env.setenv("REMOTE_MODE", "maybe")
    assert "topsecret-token" not in error_text()


@pytest.mark.parametrize("bad", ["*", "http://a.example, *", "", " , ", ","])
def test_cors_rejects_wildcard_and_empty(env, bad):
    env.setenv("CORS_ALLOWED_ORIGINS", bad)
    assert "CORS_ALLOWED_ORIGINS" in error_text()


def test_cors_split_and_strip(env):
    env.setenv("CORS_ALLOWED_ORIGINS", " http://a.example ,http://b.example,, ")
    s = make()
    assert s.cors_origins == ["http://a.example", "http://b.example"]
    assert s.CORS_ALLOWED_ORIGINS == "http://a.example,http://b.example"


def test_qdrant_exactly_one(env):
    s = make()
    assert s.QDRANT_LOCAL_PATH == Path("./data/qdrant") and s.QDRANT_URL is None
    env.delenv("QDRANT_LOCAL_PATH")
    text = error_text()
    assert "QDRANT_URL" in text and "QDRANT_LOCAL_PATH" in text  # neither
    env.setenv("QDRANT_URL", "http://localhost:6333")
    s = make()
    assert s.QDRANT_URL == "http://localhost:6333" and s.QDRANT_LOCAL_PATH is None
    env.setenv("QDRANT_LOCAL_PATH", "./data/qdrant")
    text = error_text()  # both
    assert "QDRANT_URL" in text and "QDRANT_LOCAL_PATH" in text


def test_empty_qdrant_values_count_as_unset(env):
    env.setenv("QDRANT_URL", "")
    assert make().QDRANT_URL is None


def test_other_defaults(env):
    s = make()
    assert s.DATA_DIR == Path("./data")
    assert s.QDRANT_COLLECTION == "documind_chunks"
    assert (s.OLLAMA_NUM_CTX, s.OLLAMA_KEEP_ALIVE, s.OLLAMA_THINK) == (4096, "30m", False)
    assert (s.OCR_ENGINE, s.OCR_LANG, s.OCR_ISOLATE_PROCESS) == ("paddleocr", "en", False)
    assert (s.OFFLINE_MODE, s.LOG_LEVEL, s.API_AUTH_TOKEN) == (True, "INFO", None)


def test_no_worker_concurrency_alias(env):
    env.setenv("WORKER_CONCURRENCY", "7")
    s = make()
    assert s.MAX_CONCURRENT_JOBS == 1
    assert not any("WORKER_CONCURRENCY" in n.upper() for n in Settings.model_fields)


def test_env_file_is_not_read_when_disabled(env, tmp_path):
    env.chdir(tmp_path)
    (tmp_path / ".env").write_text("MAX_UPLOAD_MB=77\n")
    assert Settings(_env_file=None).MAX_UPLOAD_MB == 25


def test_get_settings_is_cached(env):
    get_settings.cache_clear()
    try:
        assert get_settings() is get_settings()
    finally:
        get_settings.cache_clear()


def test_load_settings_or_exit_exits_nonzero_and_names_variable(env, capsys):
    env.setenv("MAX_UPLOAD_MB", "0")
    env.setenv("API_AUTH_TOKEN", "topsecret-token")
    get_settings.cache_clear()
    try:
        with pytest.raises(SystemExit) as ei:
            load_settings_or_exit()
    finally:
        get_settings.cache_clear()
    assert ei.value.code != 0
    err = capsys.readouterr().err
    assert "MAX_UPLOAD_MB" in err and "topsecret-token" not in err


def test_load_settings_or_exit_returns_settings(env):
    get_settings.cache_clear()
    try:
        assert load_settings_or_exit().CHUNK_MAX_CHARS == 500
    finally:
        get_settings.cache_clear()


def test_module_exports():
    assert config.Settings is Settings
