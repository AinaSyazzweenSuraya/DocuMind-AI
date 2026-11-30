"""Property 22: search input validation rejects invalid queries without side effects (task 40.6)."""
import tempfile
from pathlib import Path

import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from app.repositories import document_chunks_repo
from app.services.ai.retrieve import VectorPoint, point_id
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeEmbedder, FakeOcrEngine, InMemoryVectorStore, pipeline_stages

pytestmark = pytest.mark.property

TEXTS = ["alpha invoice total", "beta receipt coffee"]
WS = " \t\n\r\x0b\x0c\u00a0\u2003"


@pytest.fixture(scope="module")
def env():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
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
                    id="d1", original_filename="a.pdf", file_path="a.pdf", file_hash="h1",
                    mime_type="application/pdf", file_size=1, index_status="indexed",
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
            embedder.calls.clear()
            yield c, app, store, embedder
            app.state.jobs.shutdown(wait=True)


def _state(app, store):
    with app.state.session_factory() as s:
        chunks = [(c.chunk_index, c.page_number, c.chunk_text) for c in document_chunks_repo.list_by_document(s, "d1")]
        assert len(chunks) == len(TEXTS)  # the snapshot must be real, never empty
        docs = [(d.id, d.index_status) for d in s.query(Document).all()]
    return docs, chunks, sorted(store.points)


_blank = st.text(alphabet=st.sampled_from(WS), max_size=50)
_too_long = st.integers(1001, 1500).map(lambda n: "x" * n)
_invalid_query = st.one_of(_blank, _too_long)
_mode = st.sampled_from(["keyword", "semantic", "hybrid"])


# Feature: documind-ai, Property 22: Search input validation rejects invalid queries without side effects
# **Validates: Requirements 10.5, 10.6**
@settings(max_examples=100, deadline=None)
@given(query=_invalid_query, mode=_mode)
def test_invalid_query_rejected_without_side_effects(env, query, mode):
    c, app, store, embedder = env
    before = _state(app, store)
    r = c.post("/api/search", json={"query": query, "mode": mode})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "query" in err["fields"]
    assert embedder.calls == []
    assert _state(app, store) == before
