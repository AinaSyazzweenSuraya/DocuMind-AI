"""Builds the HealthService (task 7.2). Real database and Ollama probes (task 21.2) and a vector
store probe over the lazy singleton (task 36.2); a missing or broken store reports unavailable."""
from __future__ import annotations

from typing import Any

from app.bootstrap.ollama import build_ollama_client
from app.bootstrap.vectors import get_vector_store
from app.services.health_service import HealthService, make_database_probe


def register(app: Any, settings: Any) -> None:
    client = getattr(app.state, "ollama_client", None)
    if client is None:
        client = build_ollama_client(settings)
        app.state.ollama_client = client
    timeout_s = settings.HEALTH_PROBE_TIMEOUT_S

    def ollama_probe() -> bool:
        return client.health(timeout_s)

    def vector_probe() -> bool:
        store = getattr(app.state, "vector_store", None)
        if not callable(getattr(store, "health", None)):
            store = get_vector_store(settings)
        return store.health()

    app.state.health_service = HealthService(
        {
            "database": make_database_probe(app.state.engine),
            "ollama": ollama_probe,
            "vector_store": vector_probe,
        },
        timeout_s,
    )
