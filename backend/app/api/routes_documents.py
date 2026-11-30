"""POST /api/documents/upload (task 15.6, design 14.3/14.4). Auth is applied by the registry."""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, ValidationError as PydanticValidationError
from sqlalchemy import update
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app.config import Settings
from app.dependencies import get_db, get_settings
from app.core.errors import ConflictError, DocumentNotEligibleError, NotFoundError, ValidationAppError
from app.repositories.documents_repo import PathEscapeError
from app.services.preprocessing.page_store import PageImageStore
from app.models.document import Document
from app.repositories import (
    audit_log_repo, document_chunks_repo, documents_repo, extraction_records_repo, ocr_results_repo, review_records_repo, validation_results_repo,
)
from app.models.review_record import ReviewRecord
from app.schemas.review import ReviewSubmission
from app.services import review_service
from app.schemas.documents import (
    DocumentDetail, DocumentRecord, ExtractionOut, JobAccepted, JobRecord, ReviewOut, ValidationOut,
)
from app.services import (
    document_service, job_service, resource_gate, retry_service, upload_service, validation_service,
)
from app.bootstrap.vectors import resolve_vector_store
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
    vector_store = resolve_vector_store(request.app)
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


EXTRACTABLE_TYPES = ("invoice", "receipt", "contract")


class ExtractRequest(BaseModel):
    document_type: Literal["invoice", "receipt", "contract"] | None = None


async def _parse_extract_body(request: Request) -> str | None:
    """Optional body. An empty body means no override; anything invalid is a 422 naming ``document_type``."""
    raw = await request.body()
    if not raw.strip():
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        raise ValidationAppError(fields={"body": "must be valid JSON"}) from None
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise ValidationAppError(fields={"body": "must be a JSON object"})
    try:
        return ExtractRequest.model_validate(payload).document_type
    except PydanticValidationError:
        raise ValidationAppError(
            fields={"document_type": "must be one of invoice, receipt, contract"}
        ) from None


@router.post("/documents/{document_id}/extract", status_code=202)
async def extract_document(document_id: str, request: Request, db: Session = Depends(get_db)) -> JobAccepted:
    """Start extraction (design 6.2.1). Check order: 404, value 422, override needs NEEDS_REVIEW 409,
    effective type 422 / PROCESSING permitted 409. Checks change nothing; the success path is one transaction."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    override = await _parse_extract_body(request)
    db.refresh(doc)
    status = doc.status
    if override is not None and status != Status.NEEDS_REVIEW.value:
        raise ConflictError(
            f"Cannot override the document type: the document status is {status}, not NEEDS_REVIEW."
        )
    effective = override or doc.document_type
    if effective not in EXTRACTABLE_TYPES:
        raise DocumentNotEligibleError(
            "The document has no extractable type (invoice, receipt or contract); it cannot be extracted."
        )
    if not can_transition(status, Status.PROCESSING):
        raise ConflictError(
            f"Cannot start extraction: the document status is {status}, which cannot move to PROCESSING."
        )
    try:
        if override is not None:
            previous = doc.document_type
            audit_log_repo.add(
                db, document_id,
                previous_state=status, new_state=status, actor="api", reason="reviewer override",
                details={
                    "event": "document_type_override", "previous_type": previous,
                    "new_type": override, "source": "reviewer override",
                },
            )
            db.execute(
                update(Document).where(Document.id == document_id)
                .values(document_type=override, classification_confidence=None)
                .execution_options(synchronize_session=False)
            )
        StatusTransitionService().transition(
            db, document_id, Status.PROCESSING, actor="api", reason="extract"
        )
        job = job_service.create_and_enqueue(db, document_id, "extraction")
        job_id = job.id
        db.commit()
    except BaseException:
        db.rollback()
        raise
    request.app.state.jobs.enqueue(job_id)  # only after the commit
    return JobAccepted(job_id=job_id, status="PROCESSING", job_status="queued")


def _validator_for(request: Request):
    """Stage bundle validator, else app.state.validator, else the rule-based one over the SQL duplicate lookup."""
    from app.repositories.duplicate_lookup_repo import SqlDuplicateLookup
    from app.services.ai.validate import RuleBasedValidator

    state = request.app.state
    bundle = getattr(state, "stages", None)
    validator = getattr(bundle, "validator", None) if bundle is not None else None
    validator = validator or getattr(state, "validator", None)
    if validator is not None:
        return validator
    lookup = getattr(bundle, "duplicate_lookup", None) if bundle is not None else None
    lookup = lookup or getattr(state, "duplicate_lookup", None) or SqlDuplicateLookup(state.session_factory)
    return RuleBasedValidator(lookup)


@router.post("/documents/{document_id}/validate")
def validate_document_endpoint(
    document_id: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[ValidationOut]:
    """Run the Validator synchronously (Req 7.1, 7.2). 404 unknown, 422 untyped, 409 no extraction."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    if doc.document_type not in EXTRACTABLE_TYPES:
        raise DocumentNotEligibleError(
            "The document has no validatable type (invoice, receipt or contract); it cannot be validated."
        )
    try:
        rows = validation_service.validate_document(
            db, document_id,
            validator=_validator_for(request),
            status_service=StatusTransitionService(),
            confidence_threshold=settings.CONFIDENCE_THRESHOLD,
            actor="api",
        )
        out = [ValidationOut.model_validate(r, from_attributes=True) for r in rows]
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return out


def _check_reviewable(db: Session, document_id: str) -> None:
    """404 / 409 checks that precede body validation (design 7.4)."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("The requested resource was not found.")
    db.refresh(doc)
    if doc.status != Status.NEEDS_REVIEW.value:
        raise ConflictError(
            f"Cannot review: the document status is {doc.status}, only NEEDS_REVIEW documents can be reviewed."
        )


@router.post("/documents/{document_id}/review")
async def submit_document_review(
    document_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Submit a review (Req 8.3). 404, 409 naming the status, 422 VALIDATION_ERROR with fields.
    200 body: the review record fields plus ``status`` and ``remaining_failures``."""
    raw = await request.body()
    try:
        payload = json.loads(raw) if raw.strip() else None
    except ValueError:
        _check_reviewable(db, document_id)
        raise ValidationAppError(fields={"body": "must be valid JSON"}) from None
    try:
        if not isinstance(payload, dict):
            raise ValueError
        body = ReviewSubmission.model_validate(payload)
    except PydanticValidationError as exc:
        _check_reviewable(db, document_id)
        fields: dict[str, str] = {}
        for err in exc.errors():
            key = ".".join(str(p) for p in err["loc"]) or "body"
            fields[key] = err["msg"]
        raise ValidationAppError(fields=fields) from None
    except ValueError:
        _check_reviewable(db, document_id)
        raise ValidationAppError(fields={"body": "must be a JSON object"}) from None

    vector_store = resolve_vector_store(request.app)
    outcome = review_service.submit_review(
        db, document_id, body, _validator_for(request), StatusTransitionService(),
        vector_store=vector_store,
    )
    record = db.get(ReviewRecord, outcome.review_record_id)
    result = ReviewOut.model_validate(record, from_attributes=True).model_dump(mode="json")
    result["status"] = outcome.status
    result["remaining_failures"] = [
        {"validation_rule": r.rule_name, "result": "fail", "details": r.details or ""}
        for r in outcome.remaining_failures
    ]
    return result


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


@router.get("/documents/{document_id}/chunks")
def list_document_chunks(document_id: str, db: Session = Depends(get_db)) -> list[dict]:
    """The document's chunks in chunk_index order (task 39.6). 404 for an unknown document."""
    if db.get(Document, document_id) is None:
        raise NotFoundError("The requested resource was not found.")
    return [
        {
            "id": c.id, "document_id": c.document_id, "page_number": c.page_number,
            "chunk_index": c.chunk_index, "chunk_text": c.chunk_text,
        }
        for c in document_chunks_repo.list_by_document(db, document_id)
    ]


@router.get("/documents/{document_id}/jobs")
def list_document_jobs(document_id: str, db: Session = Depends(get_db)) -> list[JobRecord]:
    if db.get(Document, document_id) is None:
        raise NotFoundError("The requested resource was not found.")
    return [JobRecord.from_job(j) for j in job_service.list_for_document(db, document_id)]
