"""FTS5 keyword index over document_chunks with sync triggers (task 37.4, design 8.3, D-20).

External-content FTS5 table: the integer ``document_chunks.id`` is the rowid. Triggers keep it in sync
on insert, delete (including cascade deletes) and update. Existing chunks are indexed by a rebuild.

Revision ID: 0008_chunks_fts
Revises: 0007_job_start_stages
Create Date: 2025-01-08 00:00:00
"""
from typing import Sequence, Union
from alembic import op
revision: str = "0008_chunks_fts"
down_revision: Union[str, Sequence[str], None] = "0007_job_start_stages"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
def upgrade() -> None:
    conn = op.get_bind()
    if not conn.exec_driver_sql("SELECT sqlite_compileoption_used('ENABLE_FTS5')").scalar():
        raise RuntimeError(
            "SQLite was built without FTS5 (ENABLE_FTS5 is off); keyword search (chunks_fts) cannot be created. "
            "Use a Python/SQLite build with FTS5 enabled."
        )
    op.execute(
        "CREATE VIRTUAL TABLE chunks_fts USING fts5("
        "chunk_text, content='document_chunks', content_rowid='id', tokenize='unicode61')"
    )
    op.execute(
        "CREATE TRIGGER document_chunks_ai AFTER INSERT ON document_chunks BEGIN "
        "INSERT INTO chunks_fts(rowid, chunk_text) VALUES (new.id, new.chunk_text); END"
    )
    op.execute(
        "CREATE TRIGGER document_chunks_ad AFTER DELETE ON document_chunks BEGIN "
        "INSERT INTO chunks_fts(chunks_fts, rowid, chunk_text) VALUES ('delete', old.id, old.chunk_text); END"
    )
    op.execute(
        "CREATE TRIGGER document_chunks_au AFTER UPDATE ON document_chunks BEGIN "
        "INSERT INTO chunks_fts(chunks_fts, rowid, chunk_text) VALUES ('delete', old.id, old.chunk_text); "
        "INSERT INTO chunks_fts(rowid, chunk_text) VALUES (new.id, new.chunk_text); END"
    )
    op.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('rebuild')")
def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS document_chunks_au")
    op.execute("DROP TRIGGER IF EXISTS document_chunks_ad")
    op.execute("DROP TRIGGER IF EXISTS document_chunks_ai")
    op.execute("DROP TABLE IF EXISTS chunks_fts")
