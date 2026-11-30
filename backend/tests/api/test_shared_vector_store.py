"""One shared vector store everywhere (design 8.4; Req 2.6, 9.8, 9.10)."""
from types import SimpleNamespace

from app.bootstrap import jobs as jobs_bootstrap
from app.bootstrap import vectors as vectors_bootstrap
from app.services.ai.retrieve import VectorPoint
from tests.api.test_ocr_and_job_endpoints import _uploaded, _wait_terminal, ctx  # noqa: F401
from tests.fixtures.fakes import FakeOcrEngine, InMemoryVectorStore


def _seed(store, doc_id, point_id="stale"):
    store.upsert([VectorPoint(point_id, [1.0] + [0.0] * 7, {"document_id": doc_id, "document_type": "x"})])


def _app(stages=None, state_store=None):
    state = SimpleNamespace(settings=SimpleNamespace())
    if stages is not None:
        state.stages = stages
    if state_store is not None:
        state.vector_store = state_store
    return SimpleNamespace(state=state)


def test_resolve_vector_store_prefers_injected_then_state_then_real(monkeypatch):
    real = object()
    monkeypatch.setattr(vectors_bootstrap, "get_vector_store", lambda settings=None: real)
    injected, on_state = InMemoryVectorStore(), InMemoryVectorStore()
    assert vectors_bootstrap.resolve_vector_store(_app(SimpleNamespace(vector_store=injected), on_state)) is injected
    assert vectors_bootstrap.resolve_vector_store(_app(SimpleNamespace(vector_store=None), on_state)) is on_state
    assert vectors_bootstrap.resolve_vector_store(_app(None, on_state)) is on_state
    assert vectors_bootstrap.resolve_vector_store(_app()) is real


def test_jobs_deps_use_resolved_store_not_null(monkeypatch):
    captured = {}
    monkeypatch.setattr(jobs_bootstrap, "make_executor", lambda settings, deps: captured.setdefault("deps", deps))
    monkeypatch.setattr(jobs_bootstrap, "JobRunner", lambda *a, **k: object())
    store = InMemoryVectorStore()
    app = _app(None, store)
    app.state.session_factory = None
    jobs_bootstrap.register(app, app.state.settings)
    assert captured["deps"].vector_store() is store


def test_delete_removes_document_vectors_through_shared_store(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hello"))
    store = c.app.state.stages.vector_store
    doc_id = _uploaded(c, factory)
    _seed(store, doc_id)
    _seed(store, "other-doc", "keep")
    assert c.delete(f"/api/documents/{doc_id}").status_code == 204
    assert all(p.payload["document_id"] != doc_id for p in store.points.values())
    assert "keep" in store.points


def test_ocr_rerun_reset_clears_stale_vectors_through_shared_store(ctx):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hello"))
    store = c.app.state.stages.vector_store
    doc_id = _uploaded(c, factory)
    _seed(store, doc_id)
    assert "stale" in store.points
    assert c.post(f"/api/documents/{doc_id}/ocr").status_code == 202
    _wait_terminal(factory, doc_id)
    assert "stale" not in store.points
