"""Alembic setup and test database fixture (task 5.2)."""
from alembic.script import ScriptDirectory
from sqlalchemy import text

from tests.fixtures.db import make_alembic_config, new_test_db


def test_single_head():
    script = ScriptDirectory.from_config(make_alembic_config())
    assert len(script.get_heads()) == 1


def test_schema_comes_from_migrations():
    db = new_test_db()
    head = ScriptDirectory.from_config(make_alembic_config()).get_current_head()
    with db.engine.connect() as c:
        rows = c.execute(text("SELECT version_num FROM alembic_version")).all()
    assert [r[0] for r in rows] == [head]


def test_new_test_db_is_independent():
    a, b = new_test_db(), new_test_db()
    with a.engine.begin() as c:
        c.execute(text("CREATE TABLE scratch (x INTEGER)"))
        c.execute(text("INSERT INTO scratch VALUES (1)"))
    with b.engine.connect() as c:
        assert c.execute(text("SELECT name FROM sqlite_master WHERE name='scratch'")).first() is None
    with new_test_db().engine.connect() as c:
        assert c.execute(text("SELECT name FROM sqlite_master WHERE name='scratch'")).first() is None
    with c_ctx(a) as c:
        assert c.execute(text("SELECT x FROM scratch")).scalar() == 1


def c_ctx(db):
    return db.engine.connect()


def test_fixture_pragmas(test_db):
    with test_db.engine.connect() as c:
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
