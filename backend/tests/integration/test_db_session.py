"""Task 5.1: engine pragmas, session scope, JSON and UTC timestamp handling (Req 23.4)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import JSON, Integer, String, select, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import (
    Base,
    UTCDateTime,
    create_db_engine,
    make_session_factory,
    session_scope,
)


class Item(Base):
    __tablename__ = "t_item"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, default="x")
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


def _pragma(conn, name):
    return conn.exec_driver_sql(f"PRAGMA {name}").scalar()


def test_pragmas_set_on_every_new_pooled_connection(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'a.db'}", 1234)
    c1, c2 = engine.connect(), engine.connect()  # two simultaneous => two real connections
    try:
        assert c1.connection.dbapi_connection is not c2.connection.dbapi_connection
        for c in (c1, c2):
            assert str(_pragma(c, "journal_mode")).lower() == "wal"
            assert _pragma(c, "foreign_keys") == 1
            assert _pragma(c, "busy_timeout") == 1234
    finally:
        c1.close()
        c2.close()
        engine.dispose()


def test_memory_db_shares_one_connection_and_keeps_pragmas():
    engine = create_db_engine("sqlite://", 777)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with session_scope(factory) as s:
        s.add(Item(id=1))
    with session_scope(factory) as s:
        assert s.get(Item, 1) is not None
        assert s.connection().exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert s.connection().exec_driver_sql("PRAGMA busy_timeout").scalar() == 777
    engine.dispose()


def test_json_round_trip_decimal_and_date():
    engine = create_db_engine("sqlite://", 1000)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    payload = {"total": Decimal("12.50"), "day": date(2024, 3, 1)}
    with session_scope(factory) as s:
        s.add(Item(id=1, payload=payload))
    with session_scope(factory) as s:
        got = s.get(Item, 1).payload
    assert Decimal(got["total"]) == Decimal("12.50")
    assert date.fromisoformat(got["day"]) == date(2024, 3, 1)
    engine.dispose()


def test_session_scope_sessions_are_distinct_and_rollback_on_error():
    engine = create_db_engine("sqlite://", 1000)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with session_scope(factory) as a:
        pass
    with session_scope(factory) as b:
        pass
    assert a is not b
    with pytest.raises(RuntimeError):
        with session_scope(factory) as s:
            s.add(Item(id=9))
            s.flush()
            raise RuntimeError("boom")
    with session_scope(factory) as s:
        assert s.execute(select(Item)).first() is None
    engine.dispose()


def test_utc_datetime_keeps_microseconds_and_returns_aware_utc():
    engine = create_db_engine("sqlite://", 1000)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    tz = timezone(timedelta(hours=2))
    t1 = datetime(2024, 1, 2, 3, 4, 5, 123456, tzinfo=timezone.utc)
    t2 = datetime(2024, 1, 2, 5, 4, 5, 123457, tzinfo=tz)  # 03:04:05.123457 UTC
    with session_scope(factory) as s:
        s.add_all([Item(id=1, created_at=t1), Item(id=2, created_at=t2)])
    with session_scope(factory) as s:
        r1, r2 = s.get(Item, 1).created_at, s.get(Item, 2).created_at
        raw = s.execute(text("SELECT created_at FROM t_item WHERE id=1")).scalar()
    assert r1 == t1 and r1.microsecond == 123456 and r1.utcoffset() == timedelta(0)
    assert r2 == t2 and r2.microsecond == 123457 and r2 > r1
    assert raw == "2024-01-02T03:04:05.123456+00:00"
    engine.dispose()


def test_utc_datetime_rejects_naive_datetime():
    engine = create_db_engine("sqlite://", 1000)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with pytest.raises(Exception, match="naive datetime"):
        with session_scope(factory) as s:
            s.add(Item(id=1, created_at=datetime(2024, 1, 1)))
    engine.dispose()
