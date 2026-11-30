"""Non-blocking Ollama warm-up (task 21.2).

A daemon thread checks Ollama health and, if it is up, sends a one-token generate call so the
model is loaded. Failures are logged and swallowed; a failed warm-up is retried on first use.
"""
from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

WARMUP_TIMEOUT_S = 120.0


def run_warmup(client: Any, health_timeout_s: float = 2.0, timeout_s: float = WARMUP_TIMEOUT_S) -> bool:
    """Warm the model once. Returns True on success; never raises."""
    try:
        if not client.health(health_timeout_s):
            logger.info("Ollama warm-up skipped: service unavailable")
            return False
        client.warm_up(timeout_s)
        logger.info("Ollama warm-up complete")
        return True
    except Exception as exc:  # noqa: BLE001 - warm-up must never affect startup
        logger.warning("Ollama warm-up failed (%s); will retry on first use", type(exc).__name__)
        return False


def start_warmup(client: Any, health_timeout_s: float = 2.0) -> threading.Thread:
    thread = threading.Thread(
        target=run_warmup, args=(client, health_timeout_s), name="ollama-warmup", daemon=True
    )
    thread.start()
    return thread


def run_vector_warmup(embedder: Any, store: Any) -> bool:
    """Embed one dummy sentence and touch the collection. Returns True on success; never raises."""
    try:
        embedder.embed(["warm-up"])
        store.ensure_collection()
        logger.info("Embedder and vector store warm-up complete")
        return True
    except Exception as exc:  # noqa: BLE001 - warm-up must never affect startup
        logger.warning("Vector warm-up failed (%s); will retry on first use", type(exc).__name__)
        return False


def start_vector_warmup(embedder_factory: Any, store_factory: Any) -> threading.Thread:
    """Run the vector warm-up on a daemon thread. Factories are called inside the thread."""

    def target() -> None:
        try:
            run_vector_warmup(embedder_factory(), store_factory())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vector warm-up failed (%s); will retry on first use", type(exc).__name__)

    thread = threading.Thread(target=target, name="vector-warmup", daemon=True)
    thread.start()
    return thread


def register(app: Any, settings: Any) -> None:
    try:
        client = getattr(app.state, "ollama_client", None)
        if client is not None:
            app.state.ollama_warmup_thread = start_warmup(client, settings.HEALTH_PROBE_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Ollama warm-up not started (%s)", type(exc).__name__)
    try:
        if getattr(settings, "VECTOR_WARMUP", False):
            from app.bootstrap.embedder import get_embedder
            from app.bootstrap.vectors import get_vector_store

            app.state.vector_warmup_thread = start_vector_warmup(
                lambda: get_embedder(settings), lambda: get_vector_store(settings)
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Vector warm-up not started (%s)", type(exc).__name__)
