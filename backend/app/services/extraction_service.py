"""Extraction service: the stage body's logic (task 24.5, design 6.2, 6.5; Req 6.5-6.9).

One ``extraction_records`` row is stored per attempt. ``DATA_DIR/extracted/<document_id>.json`` is
written only for a ``succeeded`` extraction; a failed file save keeps the record and is noted on the
job (Req 6.9). A transport failure raises ``LlmUnavailable`` so the stage executor can retry; after
the last attempt the caller uses ``record_unavailable`` to store the ``failed`` record (Req 6.8).
Callers own the commit.
"""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.repositories import extraction_records_repo, jobs_repo
from app.repositories.documents_repo import resolve_under_data_dir
from app.services.ai.extract import Extractor


@dataclass(frozen=True)
class ExtractionRunResult:
    record_id: str
    status: str  # succeeded | invalid | failed
    error_details: str | None = None
    file_saved: bool = False
    file_error: str | None = None


def save_extracted_file(data_dir: str | Path, document_id: str, data: dict) -> Path:
    """Write the lenient JSON atomically to ``DATA_DIR/extracted/<document_id>.json``."""
    if not document_id or "/" in document_id or "\\" in document_id or ".." in document_id:
        raise ValueError("invalid document id")
    target = resolve_under_data_dir(data_dir, f"extracted/{document_id}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def run_extraction(
    session: Session,
    *,
    document_id: str,
    text: str,
    document_type: str,
    extractor: Extractor,
    model: str,
    data_dir: str | Path,
    timeout_s: float,
    job_id: str | None = None,
) -> ExtractionRunResult:
    """One extraction attempt. Raises ``LlmUnavailable`` when the model cannot be reached."""
    outcome = extractor.extract(text, document_type, timeout_s)
    record = extraction_records_repo.create(
        session,
        document_id=document_id,
        document_type=document_type,
        extraction_model=model,
        extraction_status=outcome.status,
        extracted_json=outcome.data,
        raw_output=outcome.raw_output,
        error_details=outcome.error_details,
    )
    file_saved, file_error = False, None
    if outcome.status == "succeeded" and outcome.data is not None:
        try:
            save_extracted_file(data_dir, document_id, outcome.data)
            file_saved = True
        except Exception as exc:  # the record stays; only the file is missing (Req 6.9)
            file_error = f"The extracted JSON file could not be saved: {type(exc).__name__}: {exc}"[:1000]
            if job_id is not None:
                jobs_repo.update_progress(session, job_id, error_details=file_error)
    session.flush()
    return ExtractionRunResult(record.id, outcome.status, outcome.error_details, file_saved, file_error)


def record_unavailable(
    session: Session, *, document_id: str, document_type: str, model: str, error: str
) -> ExtractionRunResult:
    """Store the ``failed`` record when the LLM was unavailable on every attempt (Req 6.8). No file."""
    record = extraction_records_repo.create(
        session,
        document_id=document_id,
        document_type=document_type,
        extraction_model=model,
        extraction_status="failed",
        extracted_json=None,
        raw_output=None,
        error_details=error[:2000],
    )
    return ExtractionRunResult(record.id, "failed", record.error_details)
