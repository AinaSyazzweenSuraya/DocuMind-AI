"""Ollama health probe wiring and non-blocking warm-up (task 21.2, Req 13.1, 13.3, 21.2)."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.bootstrap import health, warmup


class FakeClient:
    def __init__(self, healthy=True, warm_error=None, block: threading.Event | None = None):
        self.healthy = healthy
        self.warm_error = warm_error
        self.block = block
        self.warm_calls = 0

    def health(self, timeout_s=2.0):
        return self.healthy

    def warm_up(self, timeout_s=0):
        self.warm_calls += 1
        if self.block is not None:
            self.block.wait(5)
        if self.warm_error:
            raise self.warm_error


def _app(client):
    state = SimpleNamespace(ollama_client=client, engine=None)
    return SimpleNamespace(state=state)


@pytest.mark.parametrize("healthy", [True, False])
def test_health_reports_ollama_from_client(healthy):
    from sqlalchemy import create_engine

    app = _app(FakeClient(healthy))
    app.state.engine = create_engine("sqlite://")
    health.register(app, SimpleNamespace(HEALTH_PROBE_TIMEOUT_S=1.0))
    result = asyncio.run(app.state.health_service.check())
    assert result.services.ollama == ("available" if healthy else "unavailable")
    assert result.services.vector_store == "unavailable"


def test_warmup_runs_when_healthy():
    c = FakeClient()
    assert warmup.run_warmup(c) is True
    assert c.warm_calls == 1


def test_warmup_skipped_when_unhealthy():
    c = FakeClient(healthy=False)
    assert warmup.run_warmup(c) is False
    assert c.warm_calls == 0


def test_failing_warmup_never_raises():
    assert warmup.run_warmup(FakeClient(warm_error=RuntimeError("boom"))) is False


def test_register_does_not_block_startup():
    gate = threading.Event()
    c = FakeClient(block=gate)
    app = _app(c)
    warmup.register(app, SimpleNamespace(HEALTH_PROBE_TIMEOUT_S=1.0))  # returns while warm-up blocks
    thread = app.state.ollama_warmup_thread
    assert thread.daemon and thread.is_alive()
    gate.set()
    thread.join(5)
    assert not thread.is_alive()


def test_register_survives_failing_warmup():
    app = _app(FakeClient(warm_error=RuntimeError("boom")))
    warmup.register(app, SimpleNamespace(HEALTH_PROBE_TIMEOUT_S=1.0))
    app.state.ollama_warmup_thread.join(5)
