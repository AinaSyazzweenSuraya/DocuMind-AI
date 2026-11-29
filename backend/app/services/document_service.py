"""Ordered document deletion (task 17.5, design 8.4, Req 2.6-2.8, 23.5).

Order: vectors, then files under ``uploads``, ``processed`` and ``extracted``, then the database row
last (the cascade removes every child and, through triggers, the FTS rows; a queued job goes with it).
Every part is attempted; each failed part is reported by name, the row is kept and a repeat is safe
because each part is idempotent.

The document id is marked in the ``DeletionRegistry`` first, so a worker claiming a queued job for it
skips the job. The status is then read under ``BEGIN IMMEDIATE``: PROCESSING gives 409 with nothing
modified. The write lock stays held until the row is removed, so no status change can slip in.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, DeletePartialFailureError, NotFoundError
from app.core.logging import log_event
from app.models.document import Document
from app.repositories.documents_repo import PathEscapeError, resolve_under_data_dir
from app.services.deletion_registry import DeletionRegistry
from app.services.preprocessing.page_store import PageImageStore
from app.services.status_service import Status

PARTS = ("vectors", "uploads", "processed", "extracted")


def _remove_upload(data_dir: Path, file_path: str) -> None:
    target = resolve_under_data_dir(data_dir, file_path)
    if (data_dir.resolve() / "uploads") not in target.parents:
        raise PathEscapeError("original is not under uploads")
    target.unlink(missing_ok=True)


def _remove_processed(data_dir: Path, document_id: str) -> None:
    directory = PageImageStore(data_dir).document_dir(document_id)
    if directory.exists():
        shutil.rmtree(directory)


def _remove_extracted(data_dir: Path, document_id: str) -> None:
    if not document_id or "/" in document_id or "\\" in document_id or ".." in document_id:
        raise PathEscapeError("invalid document id")
    resolve_under_data_dir(data_dir, f"extracted/{document_id}.json").unlink(missing_ok=True)


def delete_document(
    session: Session,
    document_id: str,
    *,
    registry: DeletionRegistry,
    vector_store: Any,
    data_dir: str | Path,
) -> None:
    """Delete a document and everything derived from it. Raises 404, 409 or DELETE_PARTIAL_FAILURE."""
    base = Path(data_dir)
    with registry.deleting(document_id):
        session.rollback()  # end any implicit transaction so BEGIN IMMEDIATE starts a fresh one
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        try:
            doc = session.get(Document, document_id, populate_existing=True)
            if doc is None:
                raise NotFoundError("The requested resource was not found.")
            if doc.status == Status.PROCESSING.value:
                raise ConflictError.for_status(doc.status, "Cannot delete a document while it is being processed")
            file_path = doc.file_path

            steps = (
                ("vectors", lambda: vector_store.delete_document(document_id)),
                ("uploads", lambda: _remove_upload(base, file_path)),
                ("processed", lambda: _remove_processed(base, document_id)),
                ("extracted", lambda: _remove_extracted(base, document_id)),
            )
            failed: dict[str, str] = {}
            for part, step in steps:
                try:
                    step()
                except Exception as exc:  # report the part, never a path or stack
                    failed[part] = f"{part} could not be deleted ({type(exc).__name__})."
                    log_event("document.delete_part_failed", level="error", document_id=document_id, part=part)
            if failed:
                raise DeletePartialFailureError(
                    "Some parts of the delete failed: " + ", ".join(failed) + ". The document was kept; repeat the delete.",
                    failed,
                )
            session.execute(delete(Document).where(Document.id == document_id))
            session.commit()
        except BaseException:
            session.rollback()
            raise
