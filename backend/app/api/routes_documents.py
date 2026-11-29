"""POST /api/documents/upload (task 15.6, design 14.3/14.4). Auth is applied by the registry."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app.config import Settings
from app.dependencies import get_db, get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.repositories.documents_repo import PathEscapeError
from app.services.preprocessing.page_store import PageImageStore
from app.models.document import Document
from app.repositories import (
    documents_repo, extraction_records_repo, ocr_results_repo, review_records_repo, validation_results_repo,
)
from app.schemas.documents import (
    DocumentDetail, DocumentRecord, ExtractionOut, JobAccepted, JobRecord, ReviewOut, ValidationOut,
)
from app.services import document_service, job_service, resource_gate, retry_service, upload_service
from app.services.stages.base import NullVectorStore
from app.services.status_service import Status, StatusTransitionService, can_transition

router = APIRouter(prefix="/api")


@router.post("/documents/upload")
def upload_document(
    request: Request,
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    # Resource gate, then queue gate, before any byte is streamed.
    resource_gate.check_upload_gates(settings, queued_count=lambda: job_service.queued_count(db))

    validated = upload_service.validate_upload(
        file.file if file is not None else None, file.filename if file is not None else None, settings
    )

    job_ids: list[str] = []

    def enqueue(session: Session, document_id: str) -> None:
        job_ids.append(job_service.create_and_enqueue(session, document_id, "preprocessing").id)

    result = upload_service.store_upload(
        db, validated, file.filename if file is not None else None, settings, enqueue=enqueue
    )
    if not result.duplicate and job_ids:
        request.app.state.jobs.enqueue(job_ids[0])  # only after the commit in store_upload

    body = DocumentRecord.model_validate(result.document).model_dump(mode="json")
    body["duplicate"] = result.duplicate
    return JSONResponse(body, status_code=200 if result.duplicate else 201)


@router.get("/documents")
def list_documents(db: Session = Depends(get_db)) -> list[DocumentRecord]:
    return [DocumentRecord.model_validate(d) for d in documents_repo.list_by_uploaded_desc(db)]


@router.get("/documents/{document_id}")
def get_document(document_id: str, include_boxes: bool = False, db: Session = Depends(get_db)) -> DocumentDetail:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    db.refresh(doc)
    ocr = []
    for r in ocr_results_repo.list_by_document(db, document_id, include_boxes=include_boxes):
        item = {
            "page_number": r.page_number, "status": r.status, "text": r.extracted_text,
            "confidence": None, "error": r.error_details, "ocr_engine": r.ocr_engine,
            "processing_time_ms": r.processing_time_ms,
        }
        if include_boxes:
            item["bounding_boxes"] = r.bounding_boxes
        ocr.append(item)
    extraction = extraction_records_repo.latest(db, document_id)
    review = review_records_repo.latest(db, document_id)
    base = DocumentRecord.model_validate(doc).model_dump()
    return DocumentDetail(
        **base,
        jobs=[JobRecord.from_job(j) for j in job_service.list_for_document(db, document_id)],
        ocr_results=ocr,
        extraction=ExtractionOut.model_validate(extraction, from_attributes=True) if extraction else None,
        validation_results=[
            ValidationOut.model_validate(v, from_attributes=True)
            for v in validation_results_repo.list_by_document(db, document_id)
        ],
        review=ReviewOut.model_validate(review, from_attributes=True) if review else None,
    )


@router.delete("/documents/{document_id}", status_code=204)
def delete_document_endpoint(
    document_id: str, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> Response:
    """Ordered delete: vectors, files, then the row (design 8.4). 409 while PROCESSING."""
    state = request.app.state
    bundle = getattr(state, "stages", None)
    vector_store = getattr(bundle, "vector_store", None) if bundle is not None else None
    vector_store = vector_store or getattr(state, "vector_store", None) or NullVectorStore()
    document_service.delete_document(
        db,
        document_id,
        registry=state.jobs.deletion_registry,
        vector_store=vector_store,
        data_dir=settings.DATA_DIR,
    )
    return Response(status_code=204)


@router.post("/documents/{document_id}/ocr", status_code=202)
def run_ocr(document_id: str, request: Request, db: Session = Depends(get_db)) -> JobAccepted:
    """Re-run the pipeline from preprocessing (design 12.3). Transition and job insert share one transaction."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    db.refresh(doc)
    if not can_transition(doc.status, Status.PROCESSING):
        raise ConflictError(
            f"Cannot start OCR: the document status is {doc.status}, which cannot move to PROCESSING."
        )
    try:
        StatusTransitionService().transition(db, document_id, Status.PROCESSING, actor="api", reason="ocr")
        job = job_service.create_and_enqueue(db, document_id, "preprocessing")
        job_id = job.id
        db.commit()
    except BaseException:
        db.rollback()
        raise
    request.app.state.jobs.enqueue(job_id)  # only after the commit
    return JobAccepted(job_id=job_id, status="PROCESSING", job_status="queued")


@router.post("/documents/{document_id}/retry", status_code=202)
def retry_document(document_id: str, request: Request, db: Session = Depends(get_db)) -> JobAccepted:
    """Resume a FAILED document at its failed stage (design 3.5.1). Not subject to the upload queue gate."""
    try:
        job = retry_service.start_retry(db, document_id)
        job_id = job.id
        db.commit()
    except BaseException:
        db.rollback()
        raise
    request.app.state.jobs.enqueue(job_id)  # only after the commit
    return JobAccepted(job_id=job_id, status="PROCESSING", job_status="queued")


@router.get("/documents/{document_id}/pages/{page}/image")
def get_page_image(
    document_id: str,
    page: int,
    variant: str = "display",
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Serve the display (default) or OCR page image from DATA_DIR/processed (design 4.3.1)."""
    if variant not in ("display", "ocr"):
        raise ValidationAppError(fields={"variant": "must be 'display' or 'ocr'"})
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("Document not found.")
    if page < 1 or (doc.page_count is not None and page > doc.page_count):
        raise NotFoundError(f"Page {page} not found in this document.")
    try:
        path = PageImageStore(settings.DATA_DIR).resolve(doc.id, page, variant)
    except PathEscapeError:
        raise NotFoundError(f"Page {page} image not found.") from None
    if not path.is_file():
        raise NotFoundError(f"The {variant} image for page {page} was not produced.")
    return FileResponse(path, media_type="image/png")


@router.get("/documents/{document_id}/jobs")
def list_document_jobs(document_id: str, db: Session = Depends(get_db)) -> list[JobRecord]:
    if db.get(Document, document_id) is None:
        raise NotFoundError("The requested resource was not found.")
    return [JobRecord.from_job(j) for j in job_service.list_for_document(db, document_id)]
