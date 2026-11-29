"""Runs the startup sweep once the JobRunner singleton exists (task 16.8).

Modules load in name order; ``startup_sweep`` sorts after ``jobs``.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.exc import OperationalError

from app.core.logging import log_event


def register(app: Any, settings: Any) -> None:
    try:
        app.state.jobs.startup_sweep()
    except OperationalError as exc:  # schema not migrated yet: nothing to sweep, startup must not crash
        log_event("job.startup_sweep_skipped", level="warning", error=type(exc).__name__)
