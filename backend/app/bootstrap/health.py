"""Builds the HealthService (task 7.2). Real database and Ollama probes (task 21.2); the vector
store stays a placeholder until task 36.4."""
from __future__ import annotations

from typing import Any

from app.bootstrap.ollama import build_ollama_client
from app.services.health_service import (
    HealthService,
    make_database_probe,
    not_configured,
)


def register(app: Any, settings: Any) -> None:
    client = getattr(app.state, "ollama_client", None)
    if client is None:
        client = build_ollama_client(settings)
        app.state.ollama_client = client
    timeout_s = settings.HEALTH_PROBE_TIMEOUT_S

    def ollama_probe() -> bool:
        return client.health(timeout_s)

    app.state.health_service = HealthService(
        {
            "database": make_database_probe(app.state.engine),
            "ollama": ollama_probe,
            "vector_store": not_configured,
        },
        timeout_s,
    )
