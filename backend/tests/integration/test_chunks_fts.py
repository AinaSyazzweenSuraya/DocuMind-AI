"""FTS5 migration 0008 (task 37.4): searchable chunks, trigger sync, cascade delete, downgrade.

Requirements: 10.1, 22.7, 2.6
"""
from __future__ import annotations

from alembic import command
from sqlalchemy import text

from tests.fixtures.db import make_alembic_config, new_test_db
from tests.integration.test_schema_wide import _insert_document

NOW = "2025-01-01T00:00:00.000000+00:00"


def _chunk(c, doc, idx, body):  # noqa: ANN001
    c.execute(
        text(
            "INSERT INTO document_chunks (document_id, page_number, chunk_text, chunk_index, created_at)"
            " VALUES (:d, 1, :t, :i, :n)"
        ),
        {"d": doc, "t": body, "i": idx, "n": NOW},
    )


def _hits(c, q):  # noqa: ANN001
    return [
        r[0]
        for r in c.execute(
            text(
                "SELECT c.chunk_text FROM chunks_fts JOIN document_chunks c ON c.id = chunks_fts.rowid"
                " WHERE chunks_fts MATCH :q ORDER BY bm25(chunks_fts)"
            ),
            {"q": q},
        )
    ]


def _fts_rows(c):  # noqa: ANN001
    return c.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()


def test_fts_is_part_of_template_db_and_chunks_are_searchable():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c)
        _chunk(c, "doc-1", 0, "Invoice total due in thirty days")
        _chunk(c, "doc-1", 1, "Shipping address in Zürich")
        assert _hits(c, "invoice") == ["Invoice total due in thirty days"]
        assert _hits(c, "zurich") == ["Shipping address in Zürich"]  # unicode61 folds diacritics
        assert _hits(c, "zürich") == ["Shipping address in Zürich"]


def test_update_and_delete_keep_index_in_sync():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c)
        _chunk(c, "doc-1", 0, "alpha beta")
        c.execute(text("UPDATE document_chunks SET chunk_text = 'gamma delta'"))
        assert _hits(c, "alpha") == []
        assert _hits(c, "gamma") == ["gamma delta"]
        c.execute(text("DELETE FROM document_chunks"))
        assert _fts_rows(c) == 0


def test_cascade_delete_removes_fts_rows_through_triggers():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c, "doc-1", "h-1")
        _insert_document(c, "doc-2", "h-2")
        _chunk(c, "doc-1", 0, "shared keyword one")
        _chunk(c, "doc-2", 0, "shared keyword two")
        assert _fts_rows(c) == 2
        c.execute(text("DELETE FROM documents WHERE id = 'doc-1'"))
        assert _fts_rows(c) == 1
        assert _hits(c, "shared") == ["shared keyword two"]


def test_downgrade_drops_triggers_and_table_then_upgrade_reindexes():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c)
        _chunk(c, "doc-1", 0, "persisting text")
        command.downgrade(make_alembic_config(c), "0007_job_start_stages")
        names = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master"))}
        assert not {n for n in names if n.startswith("chunks_fts") or n.startswith("document_chunks_a")}
        command.upgrade(make_alembic_config(c), "head")
        assert _hits(c, "persisting") == ["persisting text"]
