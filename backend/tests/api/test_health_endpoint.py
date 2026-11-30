"""GET /api/health (task 7.2)."""
import asyncio
import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.health_service import HealthService

TOKEN = "s3cret-token-value"


def _app(tmp_path, **extra):
    return create_app(
        Settings(
            _env_file=None,
            DATABASE_URL="sqlite:///:memory:",
            OLLAMA_BASE_URL="http://127.0.0.1:9",
            OLLAMA_MODEL="m",
            EMBEDDING_MODEL="e",
            CORS_ALLOWED_ORIGINS="http://localhost:5173",
            QDRANT_LOCAL_PATH=tmp_path / "q",
            DATA_DIR=tmp_path,
            **extra,
        )
    )


async def _ok():
    return True


async def _fail():
    raise RuntimeError("down")


async def _hang():
    await asyncio.sleep(60)
    return True


def test_all_available_is_healthy(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        c.app.state.health_service = HealthService(
            {"database": _ok, "ollama": _ok, "vector_store": _ok}, 1.0
        )
        r = c.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {
        "status": "healthy",
        "services": {
            "backend": "available",
            "database": "available",
            "ollama": "available",
            "vector_store": "available",
        },
    }


def test_failing_and_hanging_probes_are_degraded_within_5s(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        c.app.state.health_service = HealthService(
            {"database": _ok, "ollama": _fail, "vector_store": _hang}, 0.2
        )
        start = time.monotonic()
        r = c.get("/api/health")
        elapsed = time.monotonic() - start
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "degraded"
    assert body["services"] == {
        "backend": "available",
        "database": "available",
        "ollama": "unavailable",
        "vector_store": "unavailable",
    }
    assert elapsed < 5


class _DownStore:
    def health(self):
        return False


def test_default_app_reports_database_only(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        c.app.state.vector_store = _DownStore()  # injected probe target; the real store is covered in 36.2 tests
        r = c.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "degraded"
    assert r.json()["services"] == {
        "backend": "available",
        "database": "available",
        "ollama": "unavailable",
        "vector_store": "unavailable",
    }


def test_no_token_needed_when_auth_configured(tmp_path):
    with TestClient(_app(tmp_path, API_AUTH_TOKEN=TOKEN)) as c:
        assert c.get("/api/health").status_code == 200
