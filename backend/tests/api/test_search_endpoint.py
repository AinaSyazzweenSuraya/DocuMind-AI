"""POST /api/search (task 40.3; Req 10.1-10.8)."""
import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from app.repositories import document_chunks_repo
from app.services.ai.retrieve import VectorPoint, VectorStoreError, point_id
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeEmbedder, FakeOcrEngine, InMemoryVectorStore, pipeline_stages

TEXTS = ["alpha invoice total", "beta receipt coffee", "gamma contract clause"]


@pytest.fixture
def env(tmp_path):
    url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    eng = create_db_engine(url, 5000)
    with eng.connect() as conn:
        alembic_command.upgrade(make_alembic_config(conn), "head")
        conn.commit()
    eng.dispose()
    settings = Settings(
        _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
    )
    stages = pipeline_stages(FakeOcrEngine(default_text="hi"))
    store, embedder = InMemoryVectorStore(), FakeEmbedder()
    stages.vector_store, stages.embedder = store, embedder
    app = create_app(settings, stages=stages)
    with TestClient(app, raise_server_exceptions=False) as c:
        with app.state.session_factory() as s:
            s.add(Document(
                id="d1", original_filename="a.pdf", file_path="a.pdf", file_hash="h1", mime_type="application/pdf",
                file_size=1, index_status="indexed",
            ))
            s.flush()
            document_chunks_repo.bulk_insert(
                s, "d1", [{"page_number": 1, "chunk_index": i, "chunk_text": t} for i, t in enumerate(TEXTS)]
            )
            s.commit()
        store.upsert([
            VectorPoint(point_id("d1", i), embedder.embed([t])[0],
                        {"document_id": "d1", "chunk_index": i, "page_number": 1, "chunk_text": t})
            for i, t in enumerate(TEXTS)
        ])
        yield c, store, embedder
        app.state.jobs.shutdown(wait=True)


KEYS = {"document_id", "original_filename", "page_number", "chunk_index", "chunk_text", "score"}


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_each_mode_returns_plain_array(env, mode):
    c, _, _ = env
    r = c.post("/api/search", json={"query": "invoice", "mode": mode})
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, list) and 1 <= len(body) <= 10
    assert set(body[0]) == KEYS and body[0]["original_filename"] == "a.pdf"
    if mode == "keyword":
        assert body[0]["chunk_text"] == TEXTS[0]


def test_no_match_returns_empty_list(env):
    c, _, _ = env
    r = c.post("/api/search", json={"query": "zzzqqq", "mode": "keyword"})
    assert r.status_code == 200 and r.json() == []


@pytest.mark.parametrize("query", ["", "   \t\n", "x" * 1001])
def test_bad_query_is_422_naming_query(env, query):
    c, _, _ = env
    r = c.post("/api/search", json={"query": query, "mode": "keyword"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "query" in err["fields"]


def test_max_length_query_accepted(env):
    c, _, _ = env
    assert c.post("/api/search", json={"query": "x" * 1000, "mode": "keyword"}).status_code == 200


@pytest.mark.parametrize("body", [{"query": "a", "mode": "fuzzy"}, {"query": "a"}])
def test_bad_or_missing_mode_is_422_naming_mode(env, body):
    c, _, _ = env
    r = c.post("/api/search", json=body)
    assert r.status_code == 422 and "mode" in r.json()["error"]["fields"]


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_vector_store_down_is_503(env, mode):
    c, store, _ = env
    store.fail_with = VectorStoreError()
    r = c.post("/api/search", json={"query": "invoice", "mode": mode})
    assert r.status_code == 503 and r.json()["error"]["code"] == "SEARCH_UNAVAILABLE"


def test_keyword_works_with_vector_store_down(env):
    c, store, _ = env
    store.fail_with = VectorStoreError()
    assert c.post("/api/search", json={"query": "invoice", "mode": "keyword"}).status_code == 200


class _SlowStore(InMemoryVectorStore):
    """Delegates to a populated store but sleeps longer than the configured timeout."""

    def __init__(self, inner: InMemoryVectorStore, delay_s: float) -> None:
        super().__init__()
        self.points = inner.points
        self._delay_s = delay_s

    def search(self, *args, **kwargs):
        import time

        time.sleep(self._delay_s)
        return super().search(*args, **kwargs)


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_vector_store_slower_than_timeout_is_503_without_partial_results(env, mode):
    """Req 10.8: a slow store gives SEARCH_UNAVAILABLE and no results, even for hybrid keyword hits."""
    c, store, _ = env
    app = c.app
    app.state.settings = app.state.settings.model_copy(update={"VECTOR_TIMEOUT_S": 1})
    app.state.stages.vector_store = _SlowStore(store, delay_s=2.5)
    r = c.post("/api/search", json={"query": "invoice", "mode": mode})
    assert r.status_code == 503
    body = r.json()
    assert body["error"]["code"] == "SEARCH_UNAVAILABLE"
    assert not isinstance(body, list) and "results" not in body
