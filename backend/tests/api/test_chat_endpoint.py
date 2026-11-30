"""POST /api/chat (task 46.2; Req 11.1, 11.2, 11.5)."""
import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.errors import LlmUnavailableError
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from app.repositories import document_chunks_repo
from app.services.ai.retrieve import VectorPoint, point_id
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import (
    FakeEmbedder, FakeOcrEngine, FakeRagGenerator, InMemoryVectorStore, pipeline_stages,
)

TEXTS = ["alpha invoice total", "beta receipt coffee"]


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
    rag = FakeRagGenerator("The total is on the invoice [1].")
    stages.vector_store, stages.embedder, stages.rag = store, embedder, rag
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
        yield c, rag
        app.state.jobs.shutdown(wait=True)


def test_success_returns_answer_and_citations(env):
    c, rag = env
    r = c.post("/api/chat", json={"question": "invoice total"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] == "The total is on the invoice [1]."
    assert body["conversation_id"]
    assert body["citations"] == [{"document_id": "d1", "original_filename": "a.pdf", "page_number": 1}]
    assert len(rag.calls) == 1


@pytest.mark.parametrize("question", ["", "   ", "\t\n ", "x" * 2001])
def test_invalid_question_is_422_and_never_calls_llm(env, question):
    c, rag = env
    r = c.post("/api/chat", json={"question": question})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "question" in err["fields"]
    assert rag.calls == []


def test_missing_question_is_422(env):
    c, rag = env
    assert c.post("/api/chat", json={}).status_code == 422
    assert rag.calls == []


def test_max_length_question_accepted(env):
    c, _ = env
    assert c.post("/api/chat", json={"question": "x" * 2000}).status_code == 200


def test_llm_failure_is_502(env):
    c, rag = env
    rag.fail_with = LlmUnavailableError()
    r = c.post("/api/chat", json={"question": "invoice total"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "LLM_UNAVAILABLE"


def test_unknown_conversation_is_404(env):
    c, rag = env
    r = c.post("/api/chat", json={"question": "invoice", "conversation_id": "nope"})
    assert r.status_code == 404
    assert rag.calls == []


# --- GET /api/chat/history (task 46.3; Req 11.6) ---

def test_history_empty(env):
    c, _ = env
    r = c.get("/api/chat/history")
    assert r.status_code == 200 and r.json() == []


def test_history_order_and_citation_fields(env):
    c, _ = env
    first = c.post("/api/chat", json={"question": "invoice total"}).json()["conversation_id"]
    c.post("/api/chat", json={"question": "second question", "conversation_id": first})
    second = c.post("/api/chat", json={"question": "other conversation"}).json()["conversation_id"]

    r = c.get("/api/chat/history")
    assert r.status_code == 200, r.text
    convs = r.json()
    assert [x["conversation_id"] for x in convs] == [first, second]
    msgs = convs[0]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert [m["content"] for m in msgs][::2] == ["invoice total", "second question"]
    stamps = [m["created_at"] for m in msgs]
    assert stamps == sorted(stamps) and convs[0]["created_at"]
    assert msgs[0]["citations"] == []
    assert msgs[1]["citations"] == [{"document_id": "d1", "original_filename": "a.pdf", "page_number": 1}]


def test_history_filter_by_conversation(env):
    c, _ = env
    a = c.post("/api/chat", json={"question": "invoice total"}).json()["conversation_id"]
    c.post("/api/chat", json={"question": "invoice again"})
    r = c.get("/api/chat/history", params={"conversation_id": a})
    assert [x["conversation_id"] for x in r.json()] == [a]
    assert c.get("/api/chat/history", params={"conversation_id": "nope"}).status_code == 404
