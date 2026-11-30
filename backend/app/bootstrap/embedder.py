"""Constructs the shared embedder once (task 36.1). The model is not loaded here."""
from __future__ import annotations

import threading
from typing import Any

from app.services.ai.embed import Embedder, SentenceTransformerEmbedder

_embedder: Embedder | None = None
_lock = threading.Lock()


def build_embedder(settings: Any) -> Embedder:
    return SentenceTransformerEmbedder(settings.EMBEDDING_MODEL)


def get_embedder(settings: Any | None = None) -> Embedder:
    """Return the process-wide embedder, creating it on first use."""
    global _embedder
    with _lock:
        if _embedder is None:
            if settings is None:
                from app.config import get_settings
                settings = get_settings()
            _embedder = build_embedder(settings)
        return _embedder


def reset_embedder() -> None:
    """Drop the cached embedder (tests)."""
    global _embedder
    with _lock:
        _embedder = None
