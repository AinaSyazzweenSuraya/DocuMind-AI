"""Data access for chat history (design 8.3, 11.4). Callers own commit/rollback."""
from __future__ import annotations
import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable, Mapping
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.models.chat import ChatCitation, ChatConversation, ChatMessage
def create_conversation(session: Session) -> ChatConversation:
    conv = ChatConversation(id=str(uuid.uuid4()), created_at=datetime.now(timezone.utc))
    session.add(conv)
    session.flush()
    return conv
def get_conversation(session: Session, conversation_id: str) -> ChatConversation | None:
    return session.get(ChatConversation, conversation_id)
def latest_conversation(session: Session) -> ChatConversation | None:
    return session.scalars(
        select(ChatConversation).order_by(ChatConversation.created_at.desc(), text("chat_conversations.rowid DESC")).limit(1)
    ).first()
def list_conversations(session: Session) -> list[ChatConversation]:
    """All conversations, oldest first."""
    return list(
        session.scalars(
            select(ChatConversation)
            .order_by(ChatConversation.created_at, text("chat_conversations.rowid"))
            .execution_options(populate_existing=True)
        )
    )


def add_message_pair(
    session: Session,
    conversation_id: str,
    question: str,
    answer: str,
    citations: Iterable[Mapping[str, object]] = (),
) -> tuple[ChatMessage, ChatMessage]:
    """Insert the user question and the assistant answer (with citations) in one flush.
    The answer is stamped 1 microsecond after the question so chronological order is stable.
    Citation dicts carry document_id, original_filename and page_number. The caller commits.
    """
    now = datetime.now(timezone.utc)
    # A coarse clock (Windows) can repeat a timestamp; keep this pair strictly after the previous message.
    last = session.scalars(
        select(ChatMessage.created_at)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc(), text("chat_messages.rowid DESC"))
        .limit(1)
    ).first()
    if last is not None:
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if now <= last:
            now = last + timedelta(microseconds=1)
    user = ChatMessage(id=str(uuid.uuid4()), conversation_id=conversation_id, role="user", content=question, created_at=now)
    assistant = ChatMessage(
        id=str(uuid.uuid4()),
        conversation_id=conversation_id,
        role="assistant",
        content=answer,
        created_at=now + timedelta(microseconds=1),
    )
    session.add_all([user, assistant])
    session.flush()
    session.add_all(
        ChatCitation(
            id=str(uuid.uuid4()),
            message_id=assistant.id,
            document_id=c["document_id"],
            original_filename=c["original_filename"],
            page_number=c["page_number"],
        )
        for c in citations
    )
    session.flush()
    return user, assistant
def list_messages(session: Session, conversation_id: str) -> list[ChatMessage]:
    """Messages of the conversation, oldest first."""
    return list(
        session.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.created_at, text("chat_messages.rowid"))
            .execution_options(populate_existing=True)
        )
    )
def list_citations(session: Session, message_id: str) -> list[ChatCitation]:
    """Citations of a message in insertion order."""
    return list(
        session.scalars(
            select(ChatCitation)
            .where(ChatCitation.message_id == message_id)
            .order_by(text("chat_citations.rowid"))
            .execution_options(populate_existing=True)
        )
    )
def list_history(session: Session, conversation_id: str) -> list[tuple[ChatMessage, list[ChatCitation]]]:
    """Chronological history: each message with its citations."""
    return [(m, list_citations(session, m.id)) for m in list_messages(session, conversation_id)]
