"""Chat flow end to end through POST /api/chat (task 46.5; Req 11.3, 11.4, 11.5, 11.8, 20.1).

The real OllamaRag runs on a FakeOllamaClient, so the local-LLM path is exercised without a network.
"""
import json

import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.core.errors import LlmUnavailableError
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from app.repositories import document_chunks_repo
from app.services.ai.rag import REFUSAL_TEXT, OllamaRag
from app.services.ai.retrieve import VectorPoint, point_id
from app.services.rag_service import build_rag_generator
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import (
    FakeEmbedder, FakeOcrEngine, FakeOllamaClient, InMemoryVectorStore, pipeline_stages,
)


def _make_env(tmp_path, pages, llm_responses):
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
    stages.vector_store, stages.embedder = store, embedder  # no stages.rag: OllamaRag is built
    app = create_app(settings, stages=stages)
    llm = FakeOllamaClient(llm_responses)
    app.state.ollama_client = llm
    return app, llm, store, embedder, pages


def _seed(app, store, embedder, pages):
    texts = [f"invoice total chunk {i}" for i in range(len(pages))]
    with app.state.session_factory() as s:
        s.add(Document(
            id="d1", original_filename="a.pdf", file_path="a.pdf", file_hash="h1", mime_type="application/pdf",
            file_size=1, index_status="indexed",
        ))
        s.flush()
        document_chunks_repo.bulk_insert(
            s, "d1", [{"page_number": p, "chunk_index": i, "chunk_text": t} for i, (p, t) in enumerate(zip(pages, texts))]
        )
        s.commit()
    store.upsert([
        VectorPoint(point_id("d1", i), embedder.embed([t])[0],
                    {"document_id": "d1", "chunk_index": i, "page_number": p, "chunk_text": t})
        for i, (p, t) in enumerate(zip(pages, texts))
    ])


def _run(tmp_path, pages, llm_responses):
    env = _make_env(tmp_path, pages, llm_responses)
    app, llm, store, embedder, _ = env
    client = TestClient(app, raise_server_exceptions=False)
    return client, app, llm, store, embedder, pages


def _counts(app):
    from app.models.chat import ChatConversation, ChatMessage  # noqa: PLC0415

    with app.state.session_factory() as s:
        return (
            s.scalar(select(func.count()).select_from(ChatConversation)),
            s.scalar(select(func.count()).select_from(ChatMessage)),
        )


def _reply(answer, used):
    return json.dumps({"answer": answer, "used_chunk_indices": used})


def test_no_chunks_is_refusal_without_calling_llm(tmp_path):
    client, app, llm, *_ = _run(tmp_path, [1], [_reply("x", [1])])
    with client as c:  # nothing indexed: the store is empty
        r = c.post("/api/chat", json={"question": "anything"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["answer"] == REFUSAL_TEXT and body["citations"] == []
        assert llm.calls == []
        hist = c.get("/api/chat/history", params={"conversation_id": body["conversation_id"]}).json()
        msgs = hist[0]["messages"]
        assert [m["content"] for m in msgs][-1] == REFUSAL_TEXT
        app.state.jobs.shutdown(wait=True)


def test_llm_timeout_leaves_history_unchanged(tmp_path):
    client, app, llm, store, embedder, pages = _run(
        tmp_path, [1, 2], [_reply("ok [1]", [1]), LlmUnavailableError("The language model timed out.")]
    )
    with client as c:
        _seed(app, store, embedder, pages)
        first = c.post("/api/chat", json={"question": "invoice total"})
        assert first.status_code == 200, first.text
        cid = first.json()["conversation_id"]
        before_counts = _counts(app)
        before_hist = c.get("/api/chat/history").json()

        r = c.post("/api/chat", json={"question": "again", "conversation_id": cid})
        assert r.status_code == 502 and r.json()["error"]["code"] == "LLM_UNAVAILABLE"
        assert _counts(app) == before_counts
        assert c.get("/api/chat/history").json() == before_hist
        app.state.jobs.shutdown(wait=True)


def test_llm_timeout_on_new_conversation_stores_nothing(tmp_path):
    client, app, llm, store, embedder, pages = _run(tmp_path, [1], [LlmUnavailableError()])
    with client as c:
        _seed(app, store, embedder, pages)
        r = c.post("/api/chat", json={"question": "invoice total"})
        assert r.status_code == 502
        assert _counts(app) == (0, 0)
        assert c.get("/api/chat/history").json() == []
        app.state.jobs.shutdown(wait=True)


@pytest.mark.parametrize("used", [[], [0], [99], [-1]])
def test_answer_without_valid_citation_becomes_refusal(tmp_path, used):
    client, app, llm, store, embedder, pages = _run(tmp_path, [1, 2], [_reply("Totally made up.", used)])
    with client as c:
        _seed(app, store, embedder, pages)
        r = c.post("/api/chat", json={"question": "invoice total"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["answer"] == REFUSAL_TEXT and body["citations"] == []
        msgs = c.get("/api/chat/history").json()[0]["messages"]
        assert msgs[-1]["content"] == REFUSAL_TEXT
        assert "made up" not in json.dumps(msgs)
        app.state.jobs.shutdown(wait=True)


def test_citations_capped_at_five_without_duplicates(tmp_path):
    pages = [1, 2, 3, 4, 5, 6, 7]
    client, app, llm, store, embedder, _ = _run(
        tmp_path, pages, [_reply("Answer.", [1, 1, 2, 3, 2, 4, 5, 6, 7])]
    )
    with client as c:
        _seed(app, store, embedder, pages)
        r = c.post("/api/chat", json={"question": "invoice total"})
        assert r.status_code == 200, r.text
        cits = r.json()["citations"]
        keys = [(x["document_id"], x["page_number"]) for x in cits]
        assert len(keys) == 5 and len(set(keys)) == 5
        stored = c.get("/api/chat/history").json()[0]["messages"][-1]["citations"]
        assert len(stored) == 5
        app.state.jobs.shutdown(wait=True)


def test_same_page_chunks_are_deduplicated(tmp_path):
    pages = [1, 1, 1]
    client, app, llm, store, embedder, _ = _run(tmp_path, pages, [_reply("Answer.", [1, 2, 3, 1])])
    with client as c:
        _seed(app, store, embedder, pages)
        r = c.post("/api/chat", json={"question": "invoice total"})
        assert r.status_code == 200, r.text
        assert [(x["document_id"], x["page_number"]) for x in r.json()["citations"]] == [("d1", 1)]
        app.state.jobs.shutdown(wait=True)


def test_local_llm_is_the_only_generation_backend(tmp_path):
    client, app, llm, store, embedder, pages = _run(tmp_path, [1, 2], [_reply("Answer.", [1])])
    with client as c:
        # Without an injected stage, generation is OllamaRag on the shared local client.
        gen = build_rag_generator(app)
        assert isinstance(gen, OllamaRag) and gen._client is app.state.ollama_client
        assert app.state.settings.OLLAMA_BASE_URL.startswith(("http://localhost", "http://127.0.0.1"))

        _seed(app, store, embedder, pages)
        r = c.post("/api/chat", json={"question": "invoice total"})
        assert r.status_code == 200, r.text
        assert r.json()["answer"] == "Answer."
        assert len(llm.calls) == 1
        assert "invoice total" in llm.calls[0]["prompt"]
        app.state.jobs.shutdown(wait=True)
