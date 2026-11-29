"""Property 49: authentication required whenever a token is configured (Req 15.6, 15.7, 15.11)."""
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app

pytestmark = pytest.mark.property

ROUTES = {
    "routes_health.py": """
        from fastapi import APIRouter
        router = APIRouter(prefix="/api/health")

        @router.get("")
        def health():
            return {"status": "healthy"}
    """,
    "routes_dummyauthprop.py": """
        from fastapi import APIRouter
        router = APIRouter(prefix="/api/dummyauthprop")

        @router.get("/thing")
        def thing():
            return {"ok": True}
    """,
}
MODULES = ("app.api.routes_health", "app.api.routes_dummyauthprop")


@pytest.fixture(scope="module")
def tmp_dir(tmp_path_factory):
    """Module-scoped: dummy routers on app.api.__path__ plus a scratch directory."""
    import app.api as pkg

    base = tmp_path_factory.mktemp("authprop")
    routes_dir = base / "routes"
    routes_dir.mkdir()
    for name, body in ROUTES.items():
        (routes_dir / name).write_text(textwrap.dedent(body), encoding="utf-8")
    mp = pytest.MonkeyPatch()
    mp.setattr(pkg, "__path__", list(pkg.__path__) + [str(routes_dir)])
    for mod in MODULES:
        mp.delitem(sys.modules, mod, raising=False)
    yield base
    mp.undo()
    for mod in MODULES:
        sys.modules.pop(mod, None)


def _settings(base, **extra):
    return Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///:memory:",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e",
        CORS_ALLOWED_ORIGINS="http://localhost:5173",
        QDRANT_LOCAL_PATH=base / "q",
        DATA_DIR=base,
        **extra,
    )


# non-empty printable ASCII without whitespace (header-safe, unaffected by strip())
tokens = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=40
)
addresses = st.sampled_from(
    ["127.0.0.1", "::1", "localhost", "10.0.0.5", "192.168.1.20", "203.0.113.9"]
)
forwarded = st.fixed_dictionaries(
    {}, optional={"X-Forwarded-For": addresses, "X-Real-IP": addresses}
)


@st.composite
def presented(draw, token):
    kind = draw(st.sampled_from(["missing", "scheme", "wrong", "correct", "bare"]))
    if kind == "missing":
        return {}
    if kind == "scheme":
        return {"Authorization": f"Basic {token}"}
    if kind == "bare":
        return {"Authorization": token}
    if kind == "wrong":
        other = draw(tokens.filter(lambda t: t != token))
        return {"Authorization": f"Bearer {other}"}
    return {"Authorization": f"Bearer {token}"}


# Feature: documind-ai, Property 49: Authentication is required whenever a token is configured, regardless of client address
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(data=st.data(), token=tokens, fwd=forwarded)
def test_auth_required_whenever_token_configured(tmp_dir, data, token, fwd):
    """**Validates: Requirements 15.6, 15.7, 15.11**"""
    auth = data.draw(presented(token))
    headers = {**auth, **fwd}
    with TestClient(create_app(_settings(tmp_dir, API_AUTH_TOKEN=token))) as c:
        r = c.get("/api/dummyauthprop/thing", headers=headers)
        if auth.get("Authorization") == f"Bearer {token}":
            assert r.status_code == 200
        else:
            assert r.status_code == 401
            assert r.json() == {
                "error": {"code": "AUTH_REQUIRED", "message": "A valid API token is required."}
            }
            assert r.headers["www-authenticate"] == "Bearer"
        # health stays open for every combination
        assert c.get("/api/health", headers=headers).status_code == 200


# Feature: documind-ai, Property 49: Authentication is required whenever a token is configured, regardless of client address
@settings(max_examples=100, deadline=None)
@given(token=st.sampled_from([None, ""]))
def test_remote_mode_without_token_refuses_to_start(token):
    """**Validates: Requirements 15.11**"""
    extra = {} if token is None else {"API_AUTH_TOKEN": token}
    with pytest.raises(ValidationError) as exc:
        Settings(
            _env_file=None,
            DATABASE_URL="sqlite:///:memory:",
            OLLAMA_BASE_URL="http://localhost:11434",
            OLLAMA_MODEL="m",
            EMBEDDING_MODEL="e",
            CORS_ALLOWED_ORIGINS="http://localhost:5173",
            QDRANT_LOCAL_PATH="./q",
            REMOTE_MODE=True,
            **extra,
        )
    assert "API_AUTH_TOKEN" in str(exc.value)
