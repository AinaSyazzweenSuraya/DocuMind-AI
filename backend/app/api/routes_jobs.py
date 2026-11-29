"""GET /api/jobs/{job_id} (task 16.10, design 12.3). Auth is applied by the registry."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.schemas.documents import JobRecord
from app.services import job_service

router = APIRouter(prefix="/api")


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db)) -> JobRecord:
    return JobRecord.from_job(job_service.get(db, job_id))
