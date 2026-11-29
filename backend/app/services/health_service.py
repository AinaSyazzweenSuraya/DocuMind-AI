"""Concurrent health aggregation (design 5.6, Req 13).

The backend probe is always ``available``. The database, Ollama and vector store probes run
concurrently, each under ``asyncio.wait_for(timeout_s)``; an exception or timeout becomes
``unavailable`` and never propagates. The whole call is capped at ``MAX_TOTAL_S`` seconds.
Probes are read-only.

Placeholders: ``unavailable_probe`` (Ollama, until task 21.2) and ``not_configured`` (vector
store, until task 36.4) always report ``unavailable``. Inject real probes through ``probes``.
"""
from __future__ import annotations

import asyncio
import inspect
from typing import Any, Awaitable, Callable, Literal, Mapping, Union

from pydantic import BaseModel
from sqlalchemy import Engine, text

ServiceState = Literal["available", "unavailable"]
Probe = Callable[[], Union[bool, Awaitable[bool]]]

MAX_TOTAL_S = 5.0
SERVICE_NAMES = ("backend", "database", "ollama", "vector_store")
DEPENDENT = ("database", "ollama", "vector_store")


class HealthServices(BaseModel):
    backend: ServiceState
    database: ServiceState
    ollama: ServiceState
    vector_store: ServiceState


class HealthResult(BaseModel):
    status: Literal["healthy", "degraded"]
    services: HealthServices


async def unavailable_probe() -> bool:
    """Placeholder Ollama probe until task 21.2."""
    return False


async def not_configured() -> bool:
    """Placeholder vector store probe until task 36.4."""
    return False


async def backend_probe() -> bool:
    return True


def make_database_probe(session_factory_or_engine: Any) -> Probe:
    """Probe running ``SELECT 1`` (read-only) on an Engine or a session factory."""

    def probe() -> bool:
        if isinstance(session_factory_or_engine, Engine):
            with session_factory_or_engine.connect() as conn:
                return conn.execute(text("SELECT 1")).scalar() == 1
        session = session_factory_or_engine()
        try:
            return session.execute(text("SELECT 1")).scalar() == 1
        finally:
            session.rollback()
            session.close()

    return probe


class HealthService:
    def __init__(self, probes: Mapping[str, Probe], timeout_s: float) -> None:
        self._probes = dict(probes)
        self._timeout_s = timeout_s

    async def _run(self, name: str) -> ServiceState:
        probe = self._probes.get(name)
        if probe is None:
            return "unavailable"
        try:
            async def call() -> bool:
                if inspect.iscoroutinefunction(probe):
                    return bool(await probe())
                result = await asyncio.to_thread(probe)
                if inspect.isawaitable(result):
                    result = await result
                return bool(result)

            ok = await asyncio.wait_for(call(), timeout=self._timeout_s)
            return "available" if ok else "unavailable"
        except Exception:  # noqa: BLE001 - timeouts and probe errors mean unavailable
            return "unavailable"

    async def check(self) -> HealthResult:
        names = list(DEPENDENT)
        states: dict[str, ServiceState] = {n: "unavailable" for n in names}
        tasks = {n: asyncio.ensure_future(self._run(n)) for n in names}
        budget = min(MAX_TOTAL_S, self._timeout_s + 1.0)
        try:
            await asyncio.wait(tasks.values(), timeout=budget)
        finally:
            for n, t in tasks.items():
                if t.done() and not t.cancelled() and t.exception() is None:
                    states[n] = t.result()
                else:
                    t.cancel()
        services = HealthServices(backend="available", **states)
        healthy = all(getattr(services, n) == "available" for n in SERVICE_NAMES)
        return HealthResult(status="healthy" if healthy else "degraded", services=services)
