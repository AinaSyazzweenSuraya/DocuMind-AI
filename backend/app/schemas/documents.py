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


class JobRecord(BaseModel):
    """One processing job (design 12.3). ``job_id`` mirrors ``id``; ``error`` mirrors ``error_details``."""

    id: str
    job_id: str
    document_id: str
    job_type: str
    start_stage: str
    current_stage: str | None = None
    status: str
    stage_progress: dict
    attempt: int
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    heartbeat_at: datetime | None = None
    deadline_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def from_job(cls, job) -> "JobRecord":
        return cls(
            id=job.id, job_id=job.id, document_id=job.document_id, job_type=job.job_type,
            start_stage=job.start_stage, current_stage=job.current_stage, status=job.status,
            stage_progress=job.stage_progress or {}, attempt=job.attempt, error=job.error_details,
            created_at=job.created_at, started_at=job.started_at, heartbeat_at=job.heartbeat_at,
            deadline_at=job.deadline_at, finished_at=job.finished_at,
        )


class JobAccepted(BaseModel):
    job_id: str
    status: DocumentStatus
    job_status: Literal["queued"]


class DocumentRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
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


class OcrPageRecord(BaseModel):
    """One OCR page. ``bounding_boxes`` is present only when requested (``include_boxes=true``)."""

    page_number: int
    status: Literal["completed", "failed"]
    text: str
    confidence: float | None = None
    error: str | None = None
    ocr_engine: str
    processing_time_ms: int | None = None


class ExtractionOut(BaseModel):
    id: str
    document_type: str
    extracted_json: dict | None = None
    raw_output: str | None = None
    extraction_model: str
    extraction_status: str
    error_details: str | None = None
    field_confidence: dict | None = None
    created_at: datetime


class ValidationOut(BaseModel):
    validation_rule: str
    result: str
    details: str


class ReviewOut(BaseModel):
    id: str
    reviewer_status: str
    corrected_json: dict | None = None
    document_type_override: str | None = None
    acknowledgements: list | None = None
    reviewer_id: str | None = None
    reviewed_at: datetime


class DocumentDetail(DocumentRecord):
    jobs: list[JobRecord] = []
    ocr_results: list[dict] = []
    extraction: ExtractionOut | None = None
    validation_results: list[ValidationOut] = []
    review: ReviewOut | None = None
