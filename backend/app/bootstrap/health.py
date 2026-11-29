"""Builds the HealthService (task 7.2). Real database probe; Ollama and vector store are placeholders
until tasks 21.2 and 36.4 replace them."""
from __future__ import annotations

from typing import Any

from app.services.health_service import (
    HealthService,
    make_database_probe,
    not_configured,
    unavailable_probe,
)


def register(app: Any, settings: Any) -> None:
    app.state.health_service = HealthService(
        {
            "database": make_database_probe(app.state.engine),
            "ollama": unavailable_probe,
            "vector_store": not_configured,
        },
        settings.HEALTH_PROBE_TIMEOUT_S,
    )
