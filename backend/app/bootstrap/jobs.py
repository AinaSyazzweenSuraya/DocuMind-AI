"""Creates the JobRunner singleton with the stage runner as its executor (tasks 16.4, 16.7)."""
from __future__ import annotations

from typing import Any

from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps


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
        from app.bootstrap.vectors import resolve_vector_store

        return resolve_vector_store(app)

    singleton: list[Any] = []

    def classifier() -> Any:
        injected = _resolve(app, "classifier")
        if injected is not None:
            return injected
        if not singleton:
            from app.bootstrap.ollama import build_ollama_client
            from app.services.ai.classify import OllamaClassifier
            from app.services.ai.prompts.registry import PromptRegistry

            client = getattr(app.state, "ollama_client", None)
            if client is None:
                client = build_ollama_client(settings)
                app.state.ollama_client = client
            singleton.append(OllamaClassifier(client, PromptRegistry(num_ctx=settings.OLLAMA_NUM_CTX)))
        return singleton[0]

    extractor_singleton: list[Any] = []

    def extractor() -> Any:
        injected = _resolve(app, "extractor")
        if injected is not None:
            return injected
        if not extractor_singleton:
            from app.bootstrap.ollama import build_ollama_client
            from app.services.ai.extract import OllamaExtractor
            from app.services.ai.prompts.registry import PromptRegistry

            client = getattr(app.state, "ollama_client", None)
            if client is None:
                client = build_ollama_client(settings)
                app.state.ollama_client = client
            extractor_singleton.append(OllamaExtractor(client, PromptRegistry(num_ctx=settings.OLLAMA_NUM_CTX)))
        return extractor_singleton[0]

    validator_singleton: list[Any] = []

    def validator() -> Any:
        injected = _resolve(app, "validator")
        if injected is not None:
            return injected
        if not validator_singleton:
            from app.repositories.duplicate_lookup_repo import SqlDuplicateLookup
            from app.services.ai.validate import RuleBasedValidator

            validator_singleton.append(RuleBasedValidator(SqlDuplicateLookup(app.state.session_factory)))
        return validator_singleton[0]

    indexer_singleton: list[Any] = []

    def indexer() -> Any:
        injected = _resolve(app, "indexer")
        if injected is not None:
            return injected
        if not indexer_singleton:
            from app.services.indexing_service import Indexer

            embedder = _resolve(app, "embedder")
            if embedder is None:
                from app.bootstrap.embedder import get_embedder

                embedder = get_embedder(settings)
            from app.bootstrap.vectors import resolve_vector_store

            store = resolve_vector_store(app)
            indexer_singleton.append(Indexer(
                    app.state.session_factory, embedder, store, max_chars=int(settings.CHUNK_MAX_CHARS)
                )
            )
        return indexer_singleton[0]

    deps = StageDeps(
        ocr_engine=ocr_engine, vector_store=vector_store, classifier=classifier, extractor=extractor,
        validator=validator, indexer=indexer,
    )
    app.state.jobs = JobRunner(app.state.session_factory, settings, executor=make_executor(settings, deps))
