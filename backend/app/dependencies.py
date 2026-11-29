"""FastAPI dependencies. Singleton providers only read ``app.state``."""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Any, Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.errors import InternalError

if TYPE_CHECKING:  # Protocols only; keep imports light
    from app.services.ai.agent import WorkflowAgent
    from app.services.ai.classify import Classifier
    from app.services.ai.embed import Embedder
    from app.services.ai.extract import Extractor
    from app.services.ai.ocr import OcrEngine
    from app.services.ai.rag import RagGenerator
    from app.services.ai.retrieve import Retriever, VectorStore
    from app.services.ai.validate import DuplicateLookup, Validator


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    """Request-scoped session; the caller's service owns commit, errors roll back."""
    session = request.app.state.session_factory()
    try:
        yield session
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


@dataclass
class Stages:
    """Bundle of pipeline stages passed to ``create_app(stages=...)``. ``None`` means "use the bootstrap singleton"."""

    ocr: "OcrEngine | None" = None
    classifier: "Classifier | None" = None
    extractor: "Extractor | None" = None
    validator: "Validator | None" = None
    duplicate_lookup: "DuplicateLookup | None" = None
    embedder: "Embedder | None" = None
    vector_store: "VectorStore | None" = None
    retriever: "Retriever | None" = None
    rag: "RagGenerator | None" = None
    agent: "WorkflowAgent | None" = None


def _stage(request: Request, name: str) -> Any:
    """Bundle entry first, then the singleton a bootstrap module put on ``app.state``."""
    state = request.app.state
    bundle = getattr(state, "stages", None)
    value = getattr(bundle, name, None) if bundle is not None else None
    if value is None:
        value = getattr(state, name, None)
    if value is None:
        raise InternalError(f"Stage '{name}' is not configured.")
    return value


def get_ocr(request: Request) -> "OcrEngine":
    return _stage(request, "ocr")


def get_classifier(request: Request) -> "Classifier":
    return _stage(request, "classifier")


def get_extractor(request: Request) -> "Extractor":
    return _stage(request, "extractor")


def get_validator(request: Request) -> "Validator":
    return _stage(request, "validator")


def get_duplicate_lookup(request: Request) -> "DuplicateLookup":
    return _stage(request, "duplicate_lookup")


def get_embedder(request: Request) -> "Embedder":
    return _stage(request, "embedder")


def get_vector_store(request: Request) -> "VectorStore":
    return _stage(request, "vector_store")


def get_retriever(request: Request) -> "Retriever":
    return _stage(request, "retriever")


def get_rag(request: Request) -> "RagGenerator":
    return _stage(request, "rag")


def get_agent(request: Request) -> "WorkflowAgent":
    return _stage(request, "agent")


STAGE_NAMES: tuple[str, ...] = tuple(f.name for f in fields(Stages))