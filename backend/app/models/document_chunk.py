"""``document_chunks`` table (design 8.2). Schema is created by migration 0006, never by create_all.
``id`` is an integer AUTOINCREMENT key: it is the rowid of the future FTS5 table and stays stable
across VACUUM. ``chunk_text`` has no upper bound here: ``CHUNK_MAX_CHARS`` is enforced by the chunker.
"""
from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base, UTCDateTime
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        String, ForeignKey("documents.id", ondelete="CASCADE", name="fk_document_chunks_document_id"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=_utcnow)
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="ck_document_chunks_page_number"),
        CheckConstraint("length(chunk_text) >= 1", name="ck_document_chunks_chunk_text_length"),
        CheckConstraint("chunk_index >= 0", name="ck_document_chunks_chunk_index"),
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_document_chunk_index"),
        Index("ix_document_chunks_document_id", "document_id"),
        {"sqlite_autoincrement": True},
    )