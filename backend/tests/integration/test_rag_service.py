"""RAG service (task 46.1; Req 11.1-11.5, 11.8) with fakes on a migrated test database."""
import pytest

from app.core.errors import LlmUnavailableError, NotFoundError, ValidationAppError
from app.models.chat import ChatCitation, ChatConversation, ChatMessage
from app.models.document import Document
from app.repositories import chat_repo, document_chunks_repo
from app.services import rag_service
from app.services.ai.prompts.registry import PromptRegistry
from app.services.ai.rag import REFUSAL_TEXT, OllamaRag
from app.services.ai.retrieve import HybridRetriever, KeywordIndex, VectorPoint, VectorStoreError, point_id
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, FakeOllamaClient, InMemoryVectorStore

TEXTS = ["alpha invoice total", "beta receipt coffee", "gamma contract clause"]


@pytest.fixture
def env():
    db = new_test_db()
    store, embedder = InMemoryVectorStore(), FakeEmbedder()
    with db.session_factory() as s:
        s.add(Document(id="d1", original_filename="a.pdf", file_path="a.pdf", file_hash="h1",
                       mime_type="application/pdf", file_size=1, index_status="indexed"))
        s.flush()
        document_chunks_repo.bulk_insert(
            s, "d1", [{"page_number": i + 1, "chunk_index": i, "chunk_text": t} for i, t in enumerate(TEXTS)]
        )
        s.commit()
    store.upsert([
        VectorPoint(point_id("d1", i), embedder.embed([t])[0],
                    {"document_id": "d1", "chunk_index": i, "page_number": i + 1, "chunk_text": t})
        for i, t in enumerate(TEXTS)
    ])
    retriever = HybridRetriever(KeywordIndex(db.engine), store, embedder, timeout_s=5)
    yield db, retriever, store
    db.engine.dispose()


def _rag(client):
    return OllamaRag(client, PromptRegistry(num_ctx=8192))


def _counts(db):
    with db.session_factory() as s:
        return tuple(s.query(m).count() for m in (ChatConversation, ChatMessage, ChatCitation))


def test_success_stores_messages_and_citations(env):
    db, retriever, _ = env
    client = FakeOllamaClient([{"answer": "The total is in the invoice.", "used_chunk_indices": [1, 1]}])
    with db.session_factory() as s:
        res = rag_service.ask(s, retriever, _rag(client), "alpha invoice total", None, 5)
    assert res.answer == "The total is in the invoice."
    assert [(c.document_id, c.original_filename) for c in res.citations] == [("d1", "a.pdf")]
    assert len(client.calls) == 1 and client.calls[0]["timeout_s"] == 5
    with db.session_factory() as s:
        msgs = chat_repo.list_messages(s, res.conversation_id)
        assert [m.role for m in msgs] == ["user", "assistant"]
        cites = chat_repo.list_citations(s, msgs[1].id)
        assert len(cites) == 1 and cites[0].page_number == res.citations[0].page_number


def test_empty_retrieval_never_calls_llm():
    class Empty:
        def search(self, q, mode, k):
            return []

    db = new_test_db()
    client = FakeOllamaClient()
    with db.session_factory() as s:
        res = rag_service.ask(s, Empty(), _rag(client), "anything", None, 5)
    assert res.answer == REFUSAL_TEXT and res.citations == [] and client.calls == []
    assert _counts(db) == (1, 2, 0)
    db.engine.dispose()


def test_llm_failure_leaves_history_unchanged(env):
    db, retriever, _ = env
    with db.session_factory() as s:
        conv = chat_repo.create_conversation(s).id
        chat_repo.add_message_pair(s, conv, "q0", "a0", [])
        s.commit()
    before = _counts(db)
    client = FakeOllamaClient([LlmUnavailableError("The language model timed out.")])
    with db.session_factory() as s, pytest.raises(LlmUnavailableError):
        rag_service.ask(s, retriever, _rag(client), "alpha invoice total", conv, 5)
    assert _counts(db) == before


def test_invalid_questions_never_reach_llm(env):
    db, retriever, _ = env
    client = FakeOllamaClient()
    for q in ["", "   \n", "x" * 2001]:
        with db.session_factory() as s, pytest.raises(ValidationAppError):
            rag_service.ask(s, retriever, _rag(client), q, None, 5)
    assert client.calls == [] and _counts(db) == (0, 0, 0)


def test_unknown_conversation_is_404_and_vector_failure_503(env):
    db, retriever, store = env
    client = FakeOllamaClient()
    with db.session_factory() as s, pytest.raises(NotFoundError):
        rag_service.ask(s, retriever, _rag(client), "alpha", "nope", 5)
    store.fail_with = VectorStoreError("down")
    with db.session_factory() as s, pytest.raises(VectorStoreError):
        rag_service.ask(s, retriever, _rag(client), "alpha invoice", None, 5)
    assert client.calls == [] and _counts(db) == (0, 0, 0)


def test_answer_without_valid_citation_becomes_refusal(env):
    db, retriever, _ = env
    client = FakeOllamaClient([{"answer": "Something.", "used_chunk_indices": [99]}])
    with db.session_factory() as s:
        res = rag_service.ask(s, retriever, _rag(client), "alpha invoice total", None, 5)
    assert res.answer == REFUSAL_TEXT and res.citations == []
