"""Retry resumption (task 16.17, design 3.5.1, Req 23.8-23.13).

``start_retry`` moves a FAILED Document to PROCESSING and queues one job that starts at the stored
``failed_stage``. It runs in the caller's transaction: the caller commits, then calls
``JobRunner.enqueue(job.id)``. The worker applies ``resume_plan(start_stage)`` and the stage-specific reset
(``pipeline._run``), so no stage before ``failed_stage`` is called again.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models.document import Document
from app.models.processing_job import ProcessingJob
from app.services import job_service
from app.services.status_service import Status, StatusTransitionService


def start_retry(
    session: Session, document_id: str, *, status_service: StatusTransitionService | None = None
) -> ProcessingJob:
    """FAILED -> PROCESSING plus one queued job at ``failed_stage``. Raises 404 / 409; no change on rejection."""
    doc = session.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    session.refresh(doc)
    if doc.status != Status.FAILED.value:
        raise ConflictError(f"Cannot retry: the document status is {doc.status}, only FAILED documents can be retried.")
    stage = doc.failed_stage
    if not stage or stage not in job_service.PIPELINE_ORDER:
        raise ConflictError("Cannot retry: the document has no recorded failed stage.")

    (status_service or StatusTransitionService()).transition(
        session, document_id, Status.PROCESSING, actor="api", reason="retry"
    )  # raises InvalidTransitionError (409) when another request won the race
    return job_service.create_and_enqueue(session, document_id, stage)
