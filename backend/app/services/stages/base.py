"""Stage body registry (task 16.7, design 3.5).

Each pipeline stage lives in its own module of this package and registers its body with
``@register_stage("<name>")``. A later phase adds ``classification.py``, ``extraction.py``,
``validation.py`` or ``indexing.py`` and nothing else changes: ``load_stage_modules`` imports every
module of the package. A body is called as ``body(ctx, timeout_s)`` inside the stage executor's retry
loop; it raises for a transient error and returns a ``StageOutcome`` for a result (including a terminal
one, such as every page failing, which is recorded and not retried).
"""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Any, Callable

from app.services.job_runner import ClaimedJob, JobRunner
from app.services.stage_executor import StageExecutor


@dataclass(frozen=True)
class StageOutcome:
    ok: bool = True
    error: str | None = None  # set when ``ok`` is False; becomes the Document's last_error
    escalates_early: bool = False  # skip the remaining stages and go to the decision step


class NullVectorStore:
    """Used when no vector store is configured: there are no vectors to delete."""

    def delete_document(self, document_id: str) -> None:
        return None


@dataclass(frozen=True)
class StageDeps:
    """Lazily resolved collaborators, so building the runner needs no OCR engine or vector store."""

    ocr_engine: Callable[[], Any]
    vector_store: Callable[[], Any] = lambda: NullVectorStore()
    classifier: Callable[[], Any] | None = None  # returns a Classifier; None means not configured
    extractor: Callable[[], Any] | None = None  # returns an Extractor; None means not configured
    validator: Callable[[], Any] | None = None  # returns a Validator; None means not configured
    indexer: Callable[[], Any] | None = None  # returns an Indexer; None means not configured


@dataclass
class StageContext:
    runner: JobRunner
    executor: StageExecutor
    claimed: ClaimedJob
    settings: Any
    deps: StageDeps
    state: dict[str, Any] = field(default_factory=dict)  # values handed from one stage to the next in a run


StageBody = Callable[[StageContext, float], StageOutcome]
_REGISTRY: dict[str, StageBody] = {}


def register_stage(name: str) -> Callable[[StageBody], StageBody]:
    def deco(fn: StageBody) -> StageBody:
        _REGISTRY[name] = fn
        return fn

    return deco


def load_stage_modules() -> None:
    """Import every stage module of this package so each registers itself."""
    package = importlib.import_module(__package__)
    for info in pkgutil.iter_modules(package.__path__):
        if info.name != "base":
            importlib.import_module(f"{__package__}.{info.name}")


def get_stage_body(name: str) -> StageBody | None:
    return _REGISTRY.get(name)


def registered_stages() -> list[str]:
    return sorted(_REGISTRY)
