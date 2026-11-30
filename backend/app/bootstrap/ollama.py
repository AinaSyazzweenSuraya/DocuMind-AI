"""Constructs the shared OllamaClient once (task 21.1). No network call happens here."""

from __future__ import annotations

import threading
from typing import Any

from app.services.ai.ollama_client import OllamaClient

_client: OllamaClient | None = None
_lock = threading.Lock()


def build_ollama_client(settings: Any) -> OllamaClient:
    return OllamaClient.from_settings(settings)


def get_ollama_client(settings: Any | None = None) -> OllamaClient:
    """Return the process-wide client, creating it on first use."""
    global _client
    with _lock:
        if _client is None:
            if settings is None:
                from app.config import get_settings

                settings = get_settings()
            _client = build_ollama_client(settings)
        return _client


def reset_ollama_client() -> None:
    """Close and drop the cached client (tests)."""
    global _client
    with _lock:
        if _client is not None:
            _client.close()
        _client = None
