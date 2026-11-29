"""App factory, lifespan, registries (task 6.1)."""
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///:memory:",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e",
        CORS_ALLOWED_ORIGINS="http://localhost:5173",
        QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path,
    )


def _extend_path(monkeypatch, package, tmp_path, files):
    import importlib

    pkg = importlib.import_module(package)
    for name, body in files.items():
        (tmp_path / name).write_text(textwrap.dedent(body), encoding="utf-8")
    monkeypatch.setattr(pkg, "__path__", list(pkg.__path__) + [str(tmp_path)])
    return pkg


def test_app_starts_and_state_is_built(settings):
    app = create_app(settings)
    with TestClient(app):
        assert app.state.settings is settings
        assert app.state.session_factory is not None


def test_openapi_works(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/openapi.json").status_code == 200


def test_unhandled_error_returns_envelope(settings):
    app = create_app(settings)

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get("/boom")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret detail" not in r.text


def test_dummy_bootstrap_module_and_router_are_discovered(settings, monkeypatch, tmp_path):
    _extend_path(monkeypatch, "app.bootstrap", tmp_path, {
        "dummy_boot.py": """
            def register(app, settings):
                app.state.dummy_boot = settings.OLLAMA_MODEL
        """,
        "no_register.py": "X = 1\n",
    })
    _extend_path(monkeypatch, "app.api", tmp_path, {
        "routes_dummy.py": """
            from fastapi import APIRouter
            router = APIRouter(prefix="/api/dummy")

            @router.get("/ping")
            def ping():
                return {"ok": True}
        """,
    })
    for mod in ("app.bootstrap.dummy_boot", "app.bootstrap.no_register", "app.api.routes_dummy"):
        monkeypatch.delitem(sys.modules, mod, raising=False)
    app = create_app(settings)
    with TestClient(app) as client:
        assert app.state.dummy_boot == "m"
        assert client.get("/api/dummy/ping").json() == {"ok": True}


def test_get_db_yields_session_from_app_state(settings):
    from fastapi import Depends
    from sqlalchemy import text

    from app.dependencies import get_db, get_settings

    app = create_app(settings)

    @app.get("/db")
    def db(session=Depends(get_db), s=Depends(get_settings)):
        return {"one": session.execute(text("select 1")).scalar(), "model": s.OLLAMA_MODEL}

    with TestClient(app) as client:
        assert client.get("/db").json() == {"one": 1, "model": "m"}
