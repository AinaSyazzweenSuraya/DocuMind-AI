"""Pydantic schemas for documents (design 8.2)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

DocumentStatus = Literal["PENDING", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"]
DocumentType = Literal["invoice", "receipt", "contract", "unclassified"]
FailedStage = Literal["preprocessing", "ocr", "indexing", "classification", "extraction", "validation"]
ReviewReason = Literal["low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed"]
IndexStatus = Literal["not_indexed", "indexed", "failed"]


class DocumentRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
    file_path: str
    file_hash: str
    mime_type: str
    file_size: int
    page_count: int | None = None
    status: DocumentStatus
    document_type: DocumentType | None = None
    classification_confidence: float | None = None
    failed_stage: FailedStage | None = None
    last_error: str | None = None
    review_reason: ReviewReason | None = None
    escalated: bool
    index_status: IndexStatus
    uploaded_at: datetime
    updated_at: datetime
