"""Creates the JobRunner singleton with the stage runner as its executor (tasks 16.4, 16.7)."""
from __future__ import annotations

from typing import Any

from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import NullVectorStore, StageDeps


def _resolve(app: Any, name: str) -> Any:
    """Bundle entry first (``create_app(stages=...)``), then a singleton on ``app.state``."""
    bundle = getattr(app.state, "stages", None)
    value = getattr(bundle, name, None) if bundle is not None else None
    return value if value is not None else getattr(app.state, name, None)


def register(app: Any, settings: Any) -> None:
    def ocr_engine() -> Any:
        engine = _resolve(app, "ocr")
        if engine is None:
            from app.bootstrap.ocr import get_ocr_engine

            engine = get_ocr_engine(settings)
        return engine

    def vector_store() -> Any:
        return _resolve(app, "vector_store") or NullVectorStore()

    deps = StageDeps(ocr_engine=ocr_engine, vector_store=vector_store)
    app.state.jobs = JobRunner(app.state.session_factory, settings, executor=make_executor(settings, deps))
