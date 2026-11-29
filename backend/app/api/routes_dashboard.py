"""GET /api/dashboard/stats (Req 12.4, 12.7). Auth is applied by the registry."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.models.document import DOCUMENT_TYPES, STATUSES, Document

router = APIRouter(prefix="/api")

NO_TYPE_KEY = "none"  # documents whose document_type is NULL (not yet classified)


@router.get("/dashboard/stats")
def dashboard_stats(db: Session = Depends(get_db)) -> dict:
    by_status = {s: 0 for s in STATUSES}
    for status, n in db.execute(select(Document.status, func.count()).group_by(Document.status)):
        by_status[status] = n

    by_type = {t: 0 for t in (*DOCUMENT_TYPES, NO_TYPE_KEY)}
    for dtype, n in db.execute(select(Document.document_type, func.count()).group_by(Document.document_type)):
        by_type[NO_TYPE_KEY if dtype is None else dtype] = n

    return {
        "by_status": by_status,
        "by_type": by_type,
        "awaiting_review": by_status["NEEDS_REVIEW"],
    }
