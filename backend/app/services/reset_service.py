"""Downstream reset step (task 16.6, design 'Re-run OCR' rule).

Deletes everything derived from a Document's pages so a run can start clean: ``ocr_results``,
``extraction_records``, ``validation_results``, ``document_chunks`` (FTS rows follow through triggers),
the Document's vectors, ``data/processed/<doc_id>/`` (unless ``keep_page_images``) and
``data/extracted/<doc_id>.json``; then ``index_status`` becomes ``not_indexed``.
``review_records`` and the original upload are never touched.

The vector store is called first because it is the step most likely to fail: a failure leaves the
database and files untouched. Files are removed last, after the database changes are flushed. The
caller owns commit/rollback.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from app.repositories import (
    document_chunks_repo,
    documents_repo,
    extraction_records_repo,
    ocr_results_repo,
    validation_results_repo,
)
from app.services.ai.retrieve import VectorStore


def reset_downstream(
    session: Session,
    document_id: str,
    keep_page_images: bool = False,
    *,
    vector_store: VectorStore,
    data_dir: str | Path,
) -> None:
    """Remove all downstream artifacts of ``document_id``. Raises on vector-store or file errors."""
    vector_store.delete_document(document_id)

    ocr_results_repo.delete_by_document(session, document_id)
    extraction_records_repo.delete_by_document(session, document_id)
    validation_results_repo.replace_for_document(session, document_id, [])
    document_chunks_repo.delete_by_document(session, document_id)
    documents_repo.set_index_status(session, document_id, "not_indexed")
    session.flush()

    base = Path(data_dir)
    processed = base / "processed" / document_id
    if not keep_page_images and processed.exists():
        shutil.rmtree(processed)
    (base / "extracted" / f"{document_id}.json").unlink(missing_ok=True)
