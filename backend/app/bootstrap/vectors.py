"""Constructs the shared vector store once per process (task 36.2).

Embedded local mode (D-26) locks its folder, so there is exactly one client per process. It is
created lazily on first use (never at import or registration) and closed at shutdown.
"""
from __future__ import annotations

import threading
from typing import Any

from app.services.ai.retrieve import QdrantVectorStore

_store: QdrantVectorStore | None = None
_key: tuple[Any, ...] | None = None
_lock = threading.Lock()


def build_vector_store(settings: Any, embedder: Any | None = None) -> QdrantVectorStore:
    from qdrant_client import QdrantClient

    if settings.QDRANT_URL:
        client = QdrantClient(url=settings.QDRANT_URL, timeout=int(settings.VECTOR_TIMEOUT_S))
    else:
        client = QdrantClient(path=str(settings.QDRANT_LOCAL_PATH))
    if embedder is None:
        from app.bootstrap.embedder import get_embedder

        embedder = get_embedder(settings)
    return QdrantVectorStore(client, settings.QDRANT_COLLECTION, lambda: embedder.dim)


def get_vector_store(settings: Any | None = None) -> QdrantVectorStore:
    """Return the process-wide store, creating it on first use (rebuilt if the target changes)."""
    global _store, _key
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    key = (str(settings.QDRANT_URL), str(settings.QDRANT_LOCAL_PATH), settings.QDRANT_COLLECTION)
    with _lock:
        if _store is not None and _key != key:
            _store.close()
            _store = None
        if _store is None:
            _store = build_vector_store(settings)
            _key = key
        return _store


def resolve_vector_store(app: Any) -> Any:
    """The one shared store: injected stage bundle, then ``app.state.vector_store``, else the lazy real one."""
    bundle = getattr(app.state, "stages", None)
    store = getattr(bundle, "vector_store", None) if bundle is not None else None
    if store is None:
        store = getattr(app.state, "vector_store", None)
    if store is None:
        store = get_vector_store(getattr(app.state, "settings", None))
    return store


def close_vector_store() -> None:
    """Close and drop the singleton (shutdown, tests)."""
    global _store, _key
    with _lock:
        if _store is not None:
            _store.close()
        _store = None
        _key = None
