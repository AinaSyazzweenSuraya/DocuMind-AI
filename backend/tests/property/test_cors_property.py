"""Property 33: CORS allow-list is exact-match only (Req 22.5, 22.6)."""
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import Settings
from app.main import create_app

pytestmark = pytest.mark.property

_label = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=8)
_host = st.builds(lambda a, b: f"{a}.{b}", _label, st.sampled_from(["example", "test", "local", "com"])) | st.just("localhost")
_origin = st.builds(
    lambda scheme, host, port: f"{scheme}://{host}" + (f":{port}" if port is not None else ""),
    st.sampled_from(["http", "https"]),
    _host,
    st.none() | st.integers(min_value=1, max_value=65535),
)


def _mutate(origin: str, kind: str) -> str:
    if kind == "scheme":
        return ("https" if origin.startswith("http://") else "http") + origin[origin.index("://"):]
    if kind == "port":
        return origin + "9" if origin.rsplit(":", 1)[-1].isdigit() and origin.count(":") > 1 else origin + ":1"
    if kind == "slash":
        return origin + "/"
    if kind == "case":
        scheme, rest = origin.split("://", 1)
        return f"{scheme}://{rest.upper()}"
    if kind == "host":
        scheme, rest = origin.split("://", 1)
        return f"{scheme}://x{rest}"
    return origin + ".evil.example"  # suffix


@st.composite
def _scenario(draw):
    configured = draw(st.lists(_origin, min_size=1, max_size=3, unique=True))
    if draw(st.booleans()):
        request_origin = draw(st.sampled_from(configured))
    else:
        base = draw(st.sampled_from(configured))
        kind = draw(st.sampled_from(["scheme", "port", "slash", "case", "host", "suffix"]))
        request_origin = _mutate(base, kind)
    return configured, request_origin


# Feature: documind-ai, Property 33: CORS headers are emitted only for exact-match configured origins
# **Validates: Requirements 22.5, 22.6**
@settings(max_examples=100, deadline=None)
@given(_scenario())
def test_cors_headers_only_for_exact_match_origins(scenario):
    configured, origin = scenario
    s = Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///:memory:",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e",
        CORS_ALLOWED_ORIGINS=",".join(configured),
        QDRANT_LOCAL_PATH=Path(tempfile.gettempdir()) / "cors_prop_q",
        DATA_DIR=Path(tempfile.gettempdir()),
    )
    allowed = origin in configured
    client = TestClient(create_app(s))  # no lifespan needed for middleware behaviour

    r = client.get("/openapi.json", headers={"Origin": origin})
    pre = client.options(
        "/api/anything",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    for resp in (r, pre):
        acao = resp.headers.get("access-control-allow-origin")
        assert acao != "*"
        if allowed:
            assert acao == origin
        else:
            assert acao is None
    if allowed:
        assert pre.status_code == 200
    else:
        assert pre.status_code == 400
