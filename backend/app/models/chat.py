"""Chat tables (design 8.3). Schema is created by migration 0009, never by create_all.
``chat_citations`` stores ``original_filename`` so history survives without joins; its ``document_id``
FK cascades so deleting a document removes the citation rows (Property 5).
"""
from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base, UTCDateTime
CHAT_ROLES = ("user", "assistant")
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
class ChatConversation(Base):
    __tablename__ = "chat_conversations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("chat_conversations.id", ondelete="CASCADE", name="fk_chat_messages_conversation_id"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
        Index("ix_chat_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )
class ChatCitation(Base):
    __tablename__ = "chat_citations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    message_id: Mapped[str] = mapped_column(
        String, ForeignKey("chat_messages.id", ondelete="CASCADE", name="fk_chat_citations_message_id"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_chat_citations_document_id"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="ck_chat_citations_page_number"),
        Index("ix_chat_citations_message_id", "message_id"),
        Index("ix_chat_citations_document_id", "document_id"),
    )
