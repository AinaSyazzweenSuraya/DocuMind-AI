"""Database-wide schema tests over the migrated schema (task 5.8).

Child tables (those with a ``document_id`` column) are discovered dynamically,
so a table added by a later migration is covered automatically. A new child
table without an entry in ``ROW_BUILDERS`` fails the tests with a clear message.

Requirements: 2.6, 14.12, 22.7, 23.4
"""
from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import create_db_engine
from tests.fixtures.db import make_alembic_config, new_test_db

NOW = "2025-01-01T00:00:00.000000+00:00"
DOC_ID = "doc-1"


def _insert_document(conn, doc_id: str = DOC_ID, file_hash: str = "h-1") -> None:  # noqa: ANN001
    conn.execute(
        text(
            "INSERT INTO documents (id, original_filename, file_path, file_hash, mime_type,"
            " file_size, uploaded_at, updated_at)"
            " VALUES (:id, 'a.pdf', '/data/a.pdf', :h, 'application/pdf', 10, :now, :now)"
        ),
        {"id": doc_id, "h": file_hash, "now": NOW},
    )


# table name -> (SQL, extra params); every statement uses :doc and :now.
ROW_BUILDERS: dict[str, str] = {
    "processing_jobs": (
        "INSERT INTO processing_jobs (id, document_id, start_stage, created_at)"
        " VALUES ('job-1', :doc, 'preprocessing', :now)"
    ),
    "audit_log": (
        "INSERT INTO audit_log (id, document_id, previous_state, new_state, actor, reason, created_at)"
        " VALUES ('aud-1', :doc, 'PENDING', 'PROCESSING', 'system', 'start', :now)"
    ),
    "ocr_results": (
        "INSERT INTO ocr_results (id, document_id, page_number, ocr_engine, status, created_at)"
        " VALUES ('ocr-1', :doc, 1, 'paddleocr', 'completed', :now)"
    ),
    "extraction_records": (
        "INSERT INTO extraction_records (id, document_id, document_type, extraction_model,"
        " extraction_status, created_at)"
        " VALUES ('ext-1', :doc, 'invoice', 'm', 'succeeded', :now)"
    ),
    "validation_results": (
        "INSERT INTO validation_results (id, document_id, validation_rule, result, details, created_at)"
        " VALUES ('val-1', :doc, 'rule', 'pass', 'ok', :now)"
    ),
    "review_records": (
        "INSERT INTO review_records (id, document_id, reviewer_status, reviewed_at)"
        " VALUES ('rev-1', :doc, 'approved', :now)"
    ),
    "document_chunks": (
        "INSERT INTO document_chunks (document_id, page_number, chunk_text, chunk_index, created_at)"
        " VALUES (:doc, 1, 'text', 0, :now)"
    ),
    "chat_citations": (
        "INSERT INTO chat_citations (id, message_id, document_id, original_filename, page_number)"
        " VALUES ('cit-1', 'msg-' || :doc, :doc, 'a.pdf', 1)"
    ),
}

# table name -> statements that must run first (parents that do not reference documents); they use :doc
# and :now only to build ids that stay unique per document.
PREREQ_BUILDERS: dict[str, list[str]] = {
    "chat_citations": [
        "INSERT INTO chat_conversations (id, created_at) VALUES ('conv-' || :doc, :now)",
        "INSERT INTO chat_messages (id, conversation_id, role, content, created_at)"
        " VALUES ('msg-' || :doc, 'conv-' || :doc, 'assistant', 'answer', :now)",
    ],
}


def run_builder(conn, table: str, params: dict, sql: str | None = None) -> None:  # noqa: ANN001
    """Run the table's prerequisite statements, then its (possibly rewritten) row builder."""
    for stmt in PREREQ_BUILDERS.get(table, []):
        conn.execute(text(stmt), params)
    conn.execute(text(sql or ROW_BUILDERS[table]), params)


def _child_tables(conn) -> list[str]:  # noqa: ANN001
    names = [
        r[0]
        for r in conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        )
    ]
    result = []
    for name in names:
        cols = [r[1] for r in conn.execute(text(f'PRAGMA table_info("{name}")'))]
        if "document_id" in cols:
            result.append(name)
    return result


def _require_builders(tables: list[str]) -> None:
    missing = [t for t in tables if t not in ROW_BUILDERS]
    assert not missing, (
        f"New table(s) with a document_id column have no row builder in ROW_BUILDERS: {missing}. "
        "Add a minimal valid INSERT for each so cascade deletion is tested."
    )


def _count(conn, table: str) -> int:  # noqa: ANN001
    return conn.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar()


def test_child_tables_discovered():
    db = new_test_db()
    with db.engine.connect() as c:
        tables = _child_tables(c)
    assert tables, "no table with a document_id column found"
    _require_builders(tables)


def test_foreign_keys_enforced():
    db = new_test_db()
    with db.engine.connect() as c:
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
        tables = _child_tables(c)
    _require_builders(tables)
    for table in tables:
        with db.engine.connect() as c:
            with pytest.raises(IntegrityError):
                # No parent document exists, so every child insert must be rejected.
                run_builder(c, table, {"doc": "missing-doc", "now": NOW})
            c.rollback()


def test_delete_document_cascades_through_every_child_table():
    db = new_test_db()
    with db.engine.begin() as c:
        tables = _child_tables(c)
        _require_builders(tables)
        _insert_document(c)
        for table in tables:
            run_builder(c, table, {"doc": DOC_ID, "now": NOW})
        for table in tables:
            assert _count(c, table) == 1, f"setup row missing in {table}"
    with db.engine.begin() as c:
        c.execute(text("DELETE FROM documents WHERE id = :id"), {"id": DOC_ID})
    with db.engine.connect() as c:
        for table in tables:
            assert _count(c, table) == 0, f"rows left in {table} after deleting the document"
        assert _count(c, "documents") == 0


def test_every_document_id_foreign_key_is_on_delete_cascade():
    db = new_test_db()
    with db.engine.connect() as c:
        tables = _child_tables(c)
        assert tables
        for table in tables:
            fks = [
                r._mapping
                for r in c.execute(text(f'PRAGMA foreign_key_list("{table}")'))
                if r._mapping["from"] == "document_id"
            ]
            assert fks, f"{table}.document_id has no foreign key"
            for fk in fks:
                assert fk["table"] == "documents" and fk["to"] == "id", table
                assert fk["on_delete"].upper() == "CASCADE", f"{table}.document_id is not ON DELETE CASCADE"


def test_file_hash_is_unique():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c, "doc-a", "same-hash")
    with db.engine.connect() as c:
        with pytest.raises(IntegrityError):
            _insert_document(c, "doc-b", "same-hash")
        c.rollback()
    with db.engine.begin() as c:
        _insert_document(c, "doc-c", "other-hash")
        assert _count(c, "documents") == 2


def test_wal_on_file_backed_database(tmp_path):
    db_file = tmp_path / "wal.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}", 5000)
    try:
        with engine.connect() as conn:
            command.upgrade(make_alembic_config(conn), "head")
            conn.commit()
        with engine.connect() as c:
            assert c.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"
            assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert "documents" in _child_tables_or_documents(c)
    finally:
        engine.dispose()
    assert db_file.exists()


def _child_tables_or_documents(conn) -> list[str]:  # noqa: ANN001
    return [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))]
