"""Data access for ``document_chunks`` (design 8.2, 9). Callers own commit/rollback."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Iterable, Mapping
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.models.document_chunk import DocumentChunk
def bulk_insert(session: Session, document_id: str, chunks: Iterable[Mapping[str, object]]) -> list[DocumentChunk]:
    """Insert chunks (dicts with page_number, chunk_text, chunk_index) in one flush.
    Rows get ascending integer ids in the given order. The caller commits.
    """
    now = datetime.now(timezone.utc)
    rows = [
        DocumentChunk(
            document_id=document_id,
            page_number=c["page_number"],
            chunk_text=c["chunk_text"],
            chunk_index=c["chunk_index"],
            created_at=now,
        )
        for c in chunks
    ]
    session.add_all(rows)
    session.flush()
    return rows
def list_by_document(session: Session, document_id: str) -> list[DocumentChunk]:
    """Chunks of the document ordered by ``chunk_index``."""
    return list(
        session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
            .execution_options(populate_existing=True)
        )
    )
def delete_by_document(session: Session, document_id: str) -> int:
    """Delete every chunk of the document; returns the number removed."""
    res = session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
    session.expire_all()
    return res.rowcount or 0