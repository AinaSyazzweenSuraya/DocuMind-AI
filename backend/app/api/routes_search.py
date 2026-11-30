"""POST /api/search (task 40.3, design 12; Req 10.1-10.8). Auth is applied by the registry."""
from __future__ import annotations

from fastapi import APIRouter, Request

from app.services import search_service
from app.services.search_service import SearchRequest, SearchResult

router = APIRouter(prefix="/api")


@router.post("/search")
def search(body: SearchRequest, request: Request) -> list[SearchResult]:
    """Plain array of up to 10 results; 422 VALIDATION_ERROR; 503 SEARCH_UNAVAILABLE."""
    retriever = search_service.build_retriever(request.app)
    return search_service.search(retriever, body.query, body.mode)
