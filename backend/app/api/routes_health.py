"""GET /api/health (Req 13). Public: exempt from bearer auth via the registry."""
from __future__ import annotations

from fastapi import APIRouter, Request

from app.services.health_service import HealthResult

router = APIRouter(prefix="/api")


@router.get("/health", response_model=HealthResult)
async def health(request: Request) -> HealthResult:
    return await request.app.state.health_service.check()
