"""Property 24 (task 46.4): invalid chat questions are rejected with 422 without invoking retrieval or the LLM."""
from __future__ import annotations

import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.chat import ChatCitation, ChatConversation, ChatMessage
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import FakeEmbedder, FakeOcrEngine, FakeRagGenerator, InMemoryVectorStore, pipeline_stages

MAX_Q = 2000
_WS = [c for c in map(chr, range(0x3001)) if c.isspace()]

_ws_only = st.text(alphabet=st.sampled_from(_WS), min_size=0, max_size=50)
_too_long_plain = st.integers(min_value=MAX_Q + 1, max_value=MAX_Q + 300).map(lambda n: "a" * n)
_too_long_padded = st.tuples(
    st.text(alphabet=st.sampled_from(_WS), max_size=10),
    st.integers(min_value=1, max_value=MAX_Q + 100),
    st.text(alphabet=st.sampled_from(_WS), max_size=10),
).map(lambda t: t[0] + "b" * t[1] + t[2]).filter(lambda s: len(s) > MAX_Q)
_too_long_ws = st.integers(min_value=MAX_Q + 1, max_value=MAX_Q + 300).map(lambda n: " " * n)
_invalid = st.one_of(_ws_only, _too_long_plain, _too_long_padded, _too_long_ws)

_valid = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Z", "Cc")), min_size=1, max_size=100
).filter(lambda s: s.strip() != "")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("chatprop")
    url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    eng = create_db_engine(url, 5000)
    with eng.connect() as conn:
        alembic_command.upgrade(make_alembic_config(conn), "head")
        conn.commit()
    eng.dispose()
    settings_ = Settings(
        _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
    )
    stages = pipeline_stages(FakeOcrEngine(default_text="hi"))
    embedder, rag = FakeEmbedder(), FakeRagGenerator("ok [1]")
    stages.vector_store, stages.embedder, stages.rag = InMemoryVectorStore(), embedder, rag
    app = create_app(settings_, stages=stages)
    with TestClient(app, raise_server_exceptions=False) as c:
        yield app, c, rag, embedder
        app.state.jobs.shutdown(wait=True)


def _row_counts(app) -> tuple[int, int, int]:
    with app.state.session_factory() as s:
        return tuple(
            s.scalar(select(func.count()).select_from(m)) for m in (ChatConversation, ChatMessage, ChatCitation)
        )


# Feature: documind-ai, Property 24: Chat input validation rejects invalid questions without invoking the LLM
# **Validates: Requirements 11.2, 11.5**
@settings(max_examples=100, deadline=None)
@given(question=_invalid)
def test_invalid_question_rejected_without_llm(env, question):
    app, client, rag, embedder = env
    before = _row_counts(app)
    r = client.post("/api/chat", json={"question": question})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "question" in err["fields"]
    assert rag.calls == []
    assert embedder.calls == []
    assert _row_counts(app) == before


# Feature: documind-ai, Property 24: Chat input validation rejects invalid questions without invoking the LLM
# **Validates: Requirements 11.2, 11.5**
@settings(max_examples=25, deadline=None)
@given(question=_valid)
def test_valid_question_passes_validation(env, question):
    _, client, _, _ = env
    r = client.post("/api/chat", json={"question": question})
    assert r.status_code != 422
