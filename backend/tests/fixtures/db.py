"""Test database fixtures (design 8.5).

The schema comes only from Alembic migrations. A session-scoped template
database is built once by running ``upgrade head`` into in-memory SQLite
(StaticPool, same pragmas as ``create_db_engine``). Each test gets an
independent copy via ``sqlite3.Connection.backup()``.

API
---
``new_test_db() -> TestDb``: plain function; returns a fresh, independent
    in-memory database with ``.engine`` (Engine) and ``.session_factory``
    (sessionmaker). Builds the template on first use.
``test_db`` fixture: function-scoped ``TestDb``, disposed after the test.
``migrated_template`` fixture: session-scoped template Engine (do not write to it).
``make_alembic_config(connection=None)``: Alembic Config for programmatic use.

Operator step for a real database (the app never migrates silently):
    cd backend; .\\.venv\\Scripts\\alembic.exe upgrade head
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import create_db_engine, make_session_factory

BACKEND_DIR = Path(__file__).resolve().parents[2]
_BUSY_TIMEOUT_MS = 5000
_template: Engine | None = None


@dataclass
class TestDb:
    __test__ = False  # not a pytest test class

    engine: Engine
    session_factory: sessionmaker[Session]


def make_alembic_config(connection=None) -> Config:  # noqa: ANN001
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _get_template() -> Engine:
    global _template
    if _template is None:
        engine = create_db_engine("sqlite://", _BUSY_TIMEOUT_MS)
        with engine.connect() as conn:
            command.upgrade(make_alembic_config(conn), "head")
            conn.commit()
        _template = engine
    return _template


def new_test_db() -> TestDb:
    """Return a fresh, independent copy of the migrated template database."""
    template = _get_template()
    engine = create_db_engine("sqlite://", _BUSY_TIMEOUT_MS)
    src = template.raw_connection()
    dst = engine.raw_connection()
    try:
        src.driver_connection.backup(dst.driver_connection)
        dst.commit()
    finally:
        dst.close()
        src.close()
    return TestDb(engine=engine, session_factory=make_session_factory(engine))


@pytest.fixture(scope="session")
def migrated_template() -> Engine:
    return _get_template()


@pytest.fixture
def test_db():
    db = new_test_db()
    try:
        yield db
    finally:
        db.engine.dispose()
