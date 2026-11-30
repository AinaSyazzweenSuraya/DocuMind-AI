"""Data access for ``documents``. There is deliberately no status setter: only
StatusTransitionService writes ``documents.status``; new rows get the column default (PENDING).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document


class PathEscapeError(ValueError):
    """A stored relative path resolves outside DATA_DIR."""


def create(
    session: Session,
    *,
    original_filename: str,
    file_path: str,
    file_hash: str,
    mime_type: str,
    file_size: int,
    page_count: int | None = None,
    id: str | None = None,
) -> Document:
    now = datetime.now(timezone.utc)
    doc = Document(
        id=id or str(uuid.uuid4()),
        original_filename=original_filename,
        file_path=file_path,
        file_hash=file_hash,
        mime_type=mime_type,
        file_size=file_size,
        page_count=page_count,
        uploaded_at=now,
        updated_at=now,
    )
    session.add(doc)
    session.flush()
    session.refresh(doc)  # load column defaults (status, escalated, index_status)
    return doc


def get(session: Session, document_id: str) -> Document | None:
    return session.get(Document, document_id)


def get_by_hash(session: Session, file_hash: str) -> Document | None:
    return session.scalars(select(Document).where(Document.file_hash == file_hash)).first()


def get_for_update(session: Session, document_id: str) -> Document | None:
    """Load a row for modification. SQLite has no row locks (no FOR UPDATE); writers are
    serialised by the database write lock, so this is a plain SELECT that bypasses stale
    identity-map state."""
    return session.scalars(
        select(Document).where(Document.id == document_id).execution_options(populate_existing=True)
    ).first()


def list_by_uploaded_desc(session: Session, limit: int | None = None, offset: int = 0) -> list[Document]:
    stmt = select(Document).order_by(Document.uploaded_at.desc(), Document.id.desc()).offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def list_needs_review(session: Session, limit: int, offset: int = 0) -> list[Document]:
    """NEEDS_REVIEW documents, oldest first (uploaded_at, then id)."""
    stmt = (
        select(Document)
        .where(Document.status == "NEEDS_REVIEW")
        .order_by(Document.uploaded_at.asc(), Document.id.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def set_classification(
    session: Session, document_id: str, document_type: str | None, confidence: float | None
) -> Document | None:
    doc = get_for_update(session, document_id)
    if doc is None:
        return None
    doc.document_type = document_type
    doc.classification_confidence = confidence
    doc.updated_at = datetime.now(timezone.utc)
    session.flush()
    return doc


def set_index_status(session: Session, document_id: str, index_status: str) -> Document | None:
    doc = get_for_update(session, document_id)
    if doc is None:
        return None
    doc.index_status = index_status
    doc.updated_at = datetime.now(timezone.utc)
    session.flush()
    return doc


def resolve_under_data_dir(data_dir: str | Path, rel: str) -> Path:
    """Resolve ``rel`` under ``data_dir``; reject absolute paths, drive paths and escapes."""
    if not rel or "\x00" in rel:
        raise PathEscapeError("invalid path")
    if (
        PurePosixPath(rel).is_absolute()
        or PureWindowsPath(rel).is_absolute()
        or PureWindowsPath(rel).drive
        or rel.startswith(("/", "\\"))
    ):
        raise PathEscapeError("absolute path is not allowed")
    base = Path(data_dir).resolve()
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        raise PathEscapeError("path escapes DATA_DIR")
    return target
