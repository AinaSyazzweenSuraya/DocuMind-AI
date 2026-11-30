"""Vector warm-up (task 36.4): fakes only, the real model is never loaded."""
from __future__ import annotations

import threading
from types import SimpleNamespace

from app.bootstrap import warmup


class FakeEmbedder:
    def __init__(self, error: Exception | None = None, gate: threading.Event | None = None) -> None:
        self.texts: list[list[str]] = []
        self.error = error
        self.gate = gate

    def embed(self, texts):
        if self.gate:
            self.gate.wait(5)
        if self.error:
            raise self.error
        self.texts.append(texts)
        return [[0.0] for _ in texts]


class FakeStore:
    def __init__(self, error: Exception | None = None) -> None:
        self.touched = 0
        self.error = error

    def ensure_collection(self):
        if self.error:
            raise self.error
        self.touched += 1


def test_warmup_embeds_and_touches_collection():
    e, s = FakeEmbedder(), FakeStore()
    assert warmup.run_vector_warmup(e, s) is True
    assert len(e.texts) == 1 and s.touched == 1


def test_failing_warmup_never_raises():
    assert warmup.run_vector_warmup(FakeEmbedder(error=RuntimeError("x")), FakeStore()) is False
    assert warmup.run_vector_warmup(FakeEmbedder(), FakeStore(error=RuntimeError("x"))) is False


def test_register_does_not_block_and_survives_failure(monkeypatch):
    gate = threading.Event()
    emb = FakeEmbedder(gate=gate)
    store = FakeStore()
    monkeypatch.setattr("app.bootstrap.embedder.get_embedder", lambda s=None: emb)
    monkeypatch.setattr("app.bootstrap.vectors.get_vector_store", lambda s=None: store)
    app = SimpleNamespace(state=SimpleNamespace())
    settings = SimpleNamespace(HEALTH_PROBE_TIMEOUT_S=1.0, VECTOR_WARMUP=True)
    warmup.register(app, settings)  # returns while the embedder is blocked
    t = app.state.vector_warmup_thread
    assert t.daemon and t.is_alive()
    gate.set()
    t.join(5)
    assert store.touched == 1


def test_factory_failure_is_swallowed(monkeypatch):
    def boom(s=None):
        raise RuntimeError("no model")

    monkeypatch.setattr("app.bootstrap.embedder.get_embedder", boom)
    app = SimpleNamespace(state=SimpleNamespace())
    warmup.register(app, SimpleNamespace(HEALTH_PROBE_TIMEOUT_S=1.0, VECTOR_WARMUP=True))
    app.state.vector_warmup_thread.join(5)
    assert not app.state.vector_warmup_thread.is_alive()


def test_disabled_by_default():
    app = SimpleNamespace(state=SimpleNamespace())
    warmup.register(app, SimpleNamespace(HEALTH_PROBE_TIMEOUT_S=1.0))
    assert not hasattr(app.state, "vector_warmup_thread")
