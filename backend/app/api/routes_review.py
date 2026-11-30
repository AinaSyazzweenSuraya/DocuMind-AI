"""GET /api/review-queue (task 32.4, design 12; Req 8.1). Auth is applied by the registry."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.errors import ValidationAppError
from app.dependencies import get_db
from app.repositories import documents_repo
from app.schemas.documents import DocumentRecord

router = APIRouter(prefix="/api")

PAGE_SIZE = 50


@router.get("/review-queue")
def review_queue(request: Request, db: Session = Depends(get_db)) -> list[DocumentRecord]:
    """NEEDS_REVIEW documents, oldest first, 50 per page. ``page`` is 1-based."""
    raw = request.query_params.get("page", "1")
    try:
        page = int(raw)
    except ValueError:
        page = 0
    if page < 1:
        raise ValidationAppError(fields={"page": "must be an integer >= 1"})
    rows = documents_repo.list_needs_review(db, PAGE_SIZE, (page - 1) * PAGE_SIZE)
    return [DocumentRecord.model_validate(d) for d in rows]
