"""Starts the JobWatchdog once the JobRunner exists (task 16.16). Sorts after ``jobs``; stopped by the lifespan."""
from __future__ import annotations

from typing import Any

from app.services.job_watchdog import JobWatchdog


def register(app: Any, settings: Any) -> None:
    watchdog = JobWatchdog(app.state.jobs, settings)
    app.state.job_watchdog = watchdog
    watchdog.start()


def shutdown(app: Any) -> None:
    """Stop the watchdog thread (idempotent; safe when it was never registered)."""
    watchdog = getattr(app.state, "job_watchdog", None)
    if watchdog is not None:
        watchdog.stop()
