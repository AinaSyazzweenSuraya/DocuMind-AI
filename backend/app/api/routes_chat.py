"""POST /api/chat (task 46.2, design 11; Req 11.1, 11.2, 11.5). Auth is applied by the registry."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.dependencies import get_db
from app.repositories import chat_repo
from app.services import rag_service, search_service
from app.services.rag_service import MAX_QUESTION_CHARS

router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    conversation_id: str | None = None

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must not be blank")
        return value


class CitationOut(BaseModel):
    document_id: str
    original_filename: str
    page_number: int


class ChatResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    conversation_id: str


class HistoryMessageOut(BaseModel):
    role: str
    content: str
    citations: list[CitationOut]
    created_at: str


class ConversationOut(BaseModel):
    conversation_id: str
    created_at: str
    messages: list[HistoryMessageOut]


def _iso(value) -> str:
    return value.isoformat()


@router.get("/chat/history")
def chat_history(conversation_id: str | None = None, session: Session = Depends(get_db)) -> list[ConversationOut]:
    """Conversations (oldest first) with messages in chronological order and their citations (Req 11.6)."""
    if conversation_id is not None:
        conv = chat_repo.get_conversation(session, conversation_id)
        if conv is None:
            raise NotFoundError("Conversation not found")
        convs = [conv]
    else:
        convs = chat_repo.list_conversations(session)
    return [
        ConversationOut(
            conversation_id=c.id,
            created_at=_iso(c.created_at),
            messages=[
                HistoryMessageOut(
                    role=m.role,
                    content=m.content,
                    created_at=_iso(m.created_at),
                    citations=[
                        CitationOut(
                            document_id=ci.document_id,
                            original_filename=ci.original_filename,
                            page_number=ci.page_number,
                        )
                        for ci in cites
                    ],
                )
                for m, cites in chat_repo.list_history(session, c.id)
            ],
        )
        for c in convs
    ]


@router.post("/chat")
def chat(body: ChatRequest, request: Request, session: Session = Depends(get_db)) -> ChatResponse:
    """Synchronous answer within CHAT_TIMEOUT_S; 422 invalid question; 502 LLM_UNAVAILABLE."""
    app = request.app
    result = rag_service.ask(
        session,
        search_service.build_retriever(app),
        rag_service.build_rag_generator(app),
        body.question,
        body.conversation_id,
        app.state.settings.CHAT_TIMEOUT_S,
    )
    return ChatResponse(
        answer=result.answer,
        citations=[CitationOut(**vars(c)) for c in result.citations],
        conversation_id=result.conversation_id,
    )
