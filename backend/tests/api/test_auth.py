"""Bearer-token authentication (task 6.4)."""
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.security import require_auth
from app.main import create_app

TOKEN = "s3cret-token-value"

ROUTES = {
    "routes_health.py": """
        from fastapi import APIRouter
        router = APIRouter(prefix="/api/health")

        @router.get("")
        def health():
            return {"status": "healthy"}
    """,
    "routes_dummyauth.py": """
        from fastapi import APIRouter
        router = APIRouter(prefix="/api/dummyauth")
        calls = []

        @router.get("/thing")
        def thing():
            calls.append(1)
            return {"ok": True}
    """,
}


def _settings(tmp_path, **extra):
    return Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///:memory:",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e",
        CORS_ALLOWED_ORIGINS="http://localhost:5173",
        QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path,
        **extra,
    )


@pytest.fixture
def make_app(monkeypatch, tmp_path):
    import app.api as pkg

    routes_dir = tmp_path / "routes"
    routes_dir.mkdir()
    for name, body in ROUTES.items():
        (routes_dir / name).write_text(textwrap.dedent(body), encoding="utf-8")
    monkeypatch.setattr(pkg, "__path__", list(pkg.__path__) + [str(routes_dir)])
    for mod in ("app.api.routes_health", "app.api.routes_dummyauth"):
        monkeypatch.delitem(sys.modules, mod, raising=False)

    def build(**extra):
        return create_app(_settings(tmp_path, **extra))

    return build


def _assert_401(r):
    assert r.status_code == 401
    assert r.json() == {
        "error": {"code": "AUTH_REQUIRED", "message": "A valid API token is required."}
    }
    assert r.headers["www-authenticate"] == "Bearer"


def test_health_needs_no_token(make_app):
    with TestClient(make_app(API_AUTH_TOKEN=TOKEN)) as c:
        assert c.get("/api/health").status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": TOKEN},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer wrong"},
        {"Authorization": f"Bearer {TOKEN}x"},
    ],
)
def test_missing_malformed_or_wrong_token_gives_same_401(make_app, headers):
    with TestClient(make_app(API_AUTH_TOKEN=TOKEN)) as c:
        from app.api import routes_dummyauth as mod

        _assert_401(c.get("/api/dummyauth/thing", headers=headers))
        assert mod.calls == []  # no operation performed


def test_correct_token_is_accepted(make_app):
    with TestClient(make_app(API_AUTH_TOKEN=TOKEN)) as c:
        r = c.get("/api/dummyauth/thing", headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200


def test_forwarded_loopback_address_still_needs_token(make_app):
    with TestClient(make_app(API_AUTH_TOKEN=TOKEN)) as c:
        _assert_401(c.get("/api/dummyauth/thing", headers={"X-Forwarded-For": "127.0.0.1"}))
        # the test client itself is not loopback-trusted either
        _assert_401(c.get("/api/dummyauth/thing", headers={"X-Real-IP": "127.0.0.1"}))


def test_no_token_configured_means_open(make_app):
    with TestClient(make_app()) as c:
        assert c.get("/api/dummyauth/thing").status_code == 200


