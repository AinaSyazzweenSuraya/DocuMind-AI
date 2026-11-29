"""Unit tests for the health aggregation service (task 7.1, Req 13)."""
from __future__ import annotations

import asyncio
import time

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.services.health_service import (
    HealthService,
    make_database_probe,
    not_configured,
    unavailable_probe,
)


async def _ok() -> bool:
    return True


async def _hang() -> bool:
    await asyncio.sleep(60)
    return True


async def _boom() -> bool:
    raise RuntimeError("down")


def _all(db=_ok, ollama=_ok, vec=_ok):
    return {"backend": _ok, "database": db, "ollama": ollama, "vector_store": vec}


def test_all_available_is_healthy():
    r = asyncio.run(HealthService(_all(), 0.5).check())
    assert r.status == "healthy"
    assert set(r.services.model_dump().values()) == {"available"}


def test_hanging_probes_cut_at_timeout_and_run_concurrently():
    svc = HealthService(_all(_hang, _hang, _hang), 0.3)
    t0 = time.monotonic()
    r = asyncio.run(svc.check())
    elapsed = time.monotonic() - t0
    assert elapsed < 0.9  # about one timeout, not three
    assert elapsed < 5
    assert r.status == "degraded"
    assert r.services.backend == "available"
    assert r.services.database == r.services.ollama == r.services.vector_store == "unavailable"


def test_exception_becomes_unavailable():
    r = asyncio.run(HealthService(_all(ollama=_boom), 0.5).check())
    assert r.status == "degraded"
    assert r.services.ollama == "unavailable"
    assert r.services.database == "available"


def test_sync_probe_runs_in_thread():
    r = asyncio.run(HealthService(_all(db=lambda: True), 0.5).check())
    assert r.services.database == "available"


def test_placeholders_are_unavailable():
    r = asyncio.run(
        HealthService(_all(ollama=unavailable_probe, vec=not_configured), 0.5).check()
    )
    assert r.services.ollama == r.services.vector_store == "unavailable"
    assert r.status == "degraded"


def test_database_probe_sqlite_memory_is_read_only():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    with engine.begin() as c:
        c.execute(text("CREATE TABLE t (x INTEGER)"))
        c.execute(text("INSERT INTO t VALUES (1)"))
    for target in (engine, sessionmaker(bind=engine)):
        assert make_database_probe(target)() is True
    r = asyncio.run(HealthService(_all(db=make_database_probe(engine)), 0.5).check())
    assert r.services.database == "available"
    with engine.connect() as c:
        assert c.execute(text("SELECT x FROM t")).fetchall() == [(1,)]
