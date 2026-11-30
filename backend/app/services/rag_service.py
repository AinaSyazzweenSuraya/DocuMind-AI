"""RAG chat service (task 46.1; Req 11.1-11.5, 11.8; design 11).

Only the current question is used for retrieval and grounding; stored history is never evidence.
Nothing is persisted unless generation succeeded, so a failure leaves the conversation unchanged.
Questions and answers are never logged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import LlmUnavailableError, NotFoundError, ValidationAppError
from app.repositories import chat_repo
from app.services.ai.rag import MAX_CITATIONS, REFUSAL_TEXT, RagGenerator
from app.services.ai.retrieve import SearchHit

MAX_QUESTION_CHARS = 2000
CHAT_TOP_K = 5


@dataclass(frozen=True)
class ChatCitation:
    document_id: str
    original_filename: str
    page_number: int


@dataclass(frozen=True)
class ChatAnswer:
    conversation_id: str
    answer: str
    citations: list[ChatCitation]


def validate_question(question: object) -> str:
    if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_CHARS:
        raise ValidationAppError(f"question must be 1 to {MAX_QUESTION_CHARS} characters and not blank")
    return question


def build_rag_generator(app: Any) -> RagGenerator:
    """The injected RAG stage (app.state.stages.rag) first, else OllamaRag on the shared client."""
    state = app.state
    injected = getattr(getattr(state, "stages", None), "rag", None)
    if injected is not None:
        return injected
    from app.services.ai.prompts.registry import PromptRegistry
    from app.services.ai.rag import OllamaRag

    client = getattr(state, "ollama_client", None)
    if client is None:
        from app.bootstrap.ollama import build_ollama_client

        client = build_ollama_client(state.settings)
        state.ollama_client = client
    return OllamaRag(client, PromptRegistry(num_ctx=state.settings.OLLAMA_NUM_CTX))


def _citations(sources: list[SearchHit], retrieved: list[SearchHit]) -> list[ChatCitation]:
    allowed = {(h.document_id, h.page_number) for h in retrieved}
    seen: set[tuple[str, int]] = set()
    out: list[ChatCitation] = []
    for h in sources:
        if (h.document_id, h.page_number) not in allowed:
            continue
        page = h.page_number if h.page_number is not None else 1
        if (h.document_id, page) in seen:
            continue
        seen.add((h.document_id, page))
        out.append(ChatCitation(h.document_id, h.original_filename or h.document_id, page))
    return out[:MAX_CITATIONS]


def ask(
    session: Session,
    retriever: Any,
    generator: RagGenerator,
    question: str,
    conversation_id: str | None,
    timeout_s: float,
) -> ChatAnswer:
    """Answer one question. Raises ValidationAppError (422), NotFoundError (404),
    SearchUnavailableError/VectorStoreError (503) or LlmUnavailableError (502)."""
    validate_question(question)
    if conversation_id is not None and chat_repo.get_conversation(session, conversation_id) is None:
        raise NotFoundError("The conversation was not found.")

    chunks = retriever.search(question, "hybrid", CHAT_TOP_K)[:CHAT_TOP_K]
    if not chunks:
        answer, citations = REFUSAL_TEXT, []
    else:
        try:
            result = generator.answer(question, chunks, timeout_s)
        except LlmUnavailableError:
            raise
        except TimeoutError as exc:
            raise LlmUnavailableError("The language model timed out.") from exc
        citations = _citations(result.sources, chunks)
        answer = result.answer
        if not citations:
            answer = REFUSAL_TEXT

    try:
        if conversation_id is None:
            conversation_id = chat_repo.create_conversation(session).id
        chat_repo.add_message_pair(
            session,
            conversation_id,
            question,
            answer,
            [
                {"document_id": c.document_id, "original_filename": c.original_filename, "page_number": c.page_number}
                for c in citations
            ],
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return ChatAnswer(conversation_id, answer, citations)
