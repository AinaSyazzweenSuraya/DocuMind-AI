"""CORS allow-list (task 6.2)."""
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ORIGIN = "http://localhost:5173"


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///:memory:",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e",
        CORS_ALLOWED_ORIGINS=ORIGIN,
        QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_exact_origin_is_allowed(client):
    r = client.get("/openapi.json", headers={"Origin": ORIGIN})
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-credentials" not in r.headers


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5174", "https://localhost:5173", ORIGIN + "/", "http://evil.example"],
)
def test_near_match_origin_is_not_allowed(client, origin):
    r = client.get("/openapi.json", headers={"Origin": origin})
    assert "access-control-allow-origin" not in r.headers


def test_preflight_works_without_token(client):
    r = client.options(
        "/api/anything",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert "POST" in r.headers["access-control-allow-methods"]
    assert "*" != r.headers["access-control-allow-origin"]


def test_preflight_from_other_origin_rejected(client):
    r = client.options(
        "/api/anything",
        headers={"Origin": "http://localhost:5174", "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers
