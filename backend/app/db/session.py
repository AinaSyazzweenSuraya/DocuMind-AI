"""Engine, SQLite connection setup, session scope and UTC timestamp type (design 8.6, 8.7)."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import Engine, String, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def json_default(o: Any) -> Any:
    """Encode Decimal (as a string, lossless), date and datetime for JSON columns."""
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, date):
        return o.isoformat()
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def json_serializer(obj: Any) -> str:
    return json.dumps(obj, default=json_default)


def _is_memory_url(url: str) -> bool:
    u = make_url(url)
    db = u.database
    return db in (None, "", ":memory:") or "mode=memory" in str(u.query.get("mode", "")) or (
        u.query.get("mode") == "memory"
    )


def create_db_engine(url: str, busy_timeout_ms: int) -> Engine:
    """Create an engine; every new DBAPI connection gets the SQLite pragmas."""
    in_memory = _is_memory_url(url)
    kwargs: dict[str, Any] = {
        "connect_args": {"check_same_thread": False},
        "json_serializer": json_serializer,
    }
    if in_memory:
        kwargs["poolclass"] = StaticPool
    elif make_url(url).drivername.startswith("sqlite") and make_url(url).database:
        Path(make_url(url).database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, **kwargs)
    timeout = int(busy_timeout_ms)

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_conn, _record):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        try:
            if not in_memory:
                cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute(f"PRAGMA busy_timeout={timeout}")
        finally:
            cur.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    """Open a new Session per call; commit on success, roll back on error, always close.

    Without ``factory`` the application factory built from settings is used.
    """
    session = (factory or get_session_factory())()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    from app.config import get_settings

    s = get_settings()
    return make_session_factory(create_db_engine(s.DATABASE_URL, s.SQLITE_BUSY_TIMEOUT_MS))


class UTCDateTime(TypeDecorator):
    """Aware datetime stored as fixed-width UTC ISO-8601 TEXT with microseconds.

    Naive datetimes are rejected with ValueError (no silent timezone guessing).
    Values read back are timezone-aware UTC.
    """

    impl = String
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> str | None:  # noqa: ANN001
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError("UTCDateTime requires a datetime")
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("naive datetime is not allowed; use a timezone-aware datetime")
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds")

    def process_result_value(self, value: str | None, dialect) -> datetime | None:  # noqa: ANN001
        if value is None:
            return None
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
