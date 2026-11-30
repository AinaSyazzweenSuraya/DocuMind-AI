"""Property 5: deleting a document leaves no trace of it and no effect on others (task 17.6).

Tables with a ``document_id`` column are discovered from the migrated schema, so tables added by
later migrations are covered. A new table without an entry in ``ROW_BUILDERS`` (tests/integration/
test_schema_wide.py) fails with a clear message. FTS5 tables are covered through the same discovery
(when they carry ``document_id``) and through a total-row check when they exist.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import inspect, text

from app.services.ai.retrieve import VectorPoint
from app.services.deletion_registry import DeletionRegistry
from app.services.document_service import delete_document
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import InMemoryVectorStore
from tests.integration.test_schema_wide import NOW, ROW_BUILDERS, run_builder

pytestmark = pytest.mark.property

DELETABLE = ["PENDING", "NEEDS_REVIEW", "COMPLETED", "FAILED"]


def _child_tables(engine) -> list[str]:  # noqa: ANN001
    insp = inspect(engine)
    return sorted(t for t in insp.get_table_names() if "document_id" in [c["name"] for c in insp.get_columns(t)])


def _builder_sql(table: str) -> str:
    """Make the shared builder SQL usable for several documents (unique text primary key)."""
    sql = ROW_BUILDERS[table]
    return re.sub(r"VALUES \('[^']*'", "VALUES (:rid", sql, count=1) if "(id," in sql else sql


def _rows(conn, table: str, doc_id: str) -> list[tuple]:  # noqa: ANN001
    res = conn.execute(text(f'SELECT * FROM "{table}" WHERE document_id = :d ORDER BY 1'), {"d": doc_id})
    return [tuple(r) for r in res]


def _insert_doc(conn, doc_id: str, status: str) -> None:  # noqa: ANN001
    conn.execute(
        text(
            "INSERT INTO documents (id, original_filename, file_path, file_hash, mime_type, file_size,"
            " uploaded_at, updated_at, status, failed_stage, last_error, review_reason)"
            " VALUES (:id, :n, :p, :id, 'application/pdf', 10, :now, :now, :st, :fs, :le, :rr)"
        ),
        {
            "id": doc_id, "n": f"{doc_id}.pdf", "p": f"uploads/{doc_id}.pdf", "now": NOW, "st": status,
            "fs": "ocr" if status == "FAILED" else None,
            "le": "boom" if status == "FAILED" else None,
            "rr": "low_confidence" if status == "NEEDS_REVIEW" else None,
        },
    )


def _tree(data: Path, doc_id: str) -> dict[str, bytes]:
    out = {}
    for rel in (f"uploads/{doc_id}.pdf", f"extracted/{doc_id}.json"):
        p = data / rel
        if p.exists():
            out[rel] = p.read_bytes()
    for p in sorted((data / "processed" / doc_id).rglob("*")) if (data / "processed" / doc_id).exists() else []:
        if p.is_file():
            out[p.relative_to(data).as_posix()] = p.read_bytes()
    return out


# Feature: documind-ai, Property 5: Deleting a document leaves no trace of it and no effect on others
# **Validates: Requirements 2.6, 2.7, 20.9**
@settings(max_examples=100, deadline=None)
@given(
    chunks=st.integers(1, 4),
    vectors=st.integers(1, 5),
    images=st.integers(0, 3),
    payload=st.binary(min_size=1, max_size=32),
    status_a=st.sampled_from(DELETABLE),
    status_b=st.sampled_from(DELETABLE + ["PROCESSING"]),
    delete_first=st.booleans(),
)
def test_delete_leaves_no_trace_and_no_effect_on_others(chunks, vectors, images, payload, status_a, status_b, delete_first):
    db = new_test_db()
    vs = InMemoryVectorStore()
    ids = ("doc-a", "doc-b")
    target, other = ids if delete_first else ids[::-1]
    statuses = {target: status_a, other: status_b}
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        (data / "uploads").mkdir()
        (data / "extracted").mkdir()
        tables = _child_tables(db.engine)
        assert tables, "no table with a document_id column found"
        missing = [t for t in tables if t not in ROW_BUILDERS]
        assert not missing, f"New table(s) with a document_id column have no row builder in ROW_BUILDERS: {missing}"

        with db.engine.begin() as c:
            for d in ids:
                _insert_doc(c, d, statuses[d])
                for t in tables:
                    if t == "document_chunks":
                        for i in range(chunks):
                            c.execute(
                                text(
                                    "INSERT INTO document_chunks (document_id, page_number, chunk_text, chunk_index,"
                                    " created_at) VALUES (:doc, 1, :t, :i, :now)"
                                ),
                                {"doc": d, "t": f"{d} chunk {i}", "i": i, "now": NOW},
                            )
                    else:
                        run_builder(c, t, {"doc": d, "now": NOW, "rid": f"{t}-{d}"}, sql=_builder_sql(t))
                (data / "uploads" / f"{d}.pdf").write_bytes(payload + d.encode())
                (data / "extracted" / f"{d}.json").write_bytes(b"{" + payload.hex().encode() + b"}")
                if images:
                    (data / "processed" / d).mkdir(parents=True)
                    for i in range(images):
                        (data / "processed" / d / f"{i}.png").write_bytes(payload + bytes([i]))
        vs.upsert([VectorPoint(f"{d}-{i}", [1.0, 0.0], {"document_id": d}) for d in ids for i in range(vectors)])

        with db.engine.connect() as c:
            for t in tables:
                for d in ids:
                    assert _rows(c, t, d), f"setup row missing in {t} for {d}"
            before_rows = {t: _rows(c, t, other) for t in tables}
            before_docs = tuple(c.execute(text("SELECT * FROM documents WHERE id = :d"), {"d": other}).one())
        before_files = _tree(data, other)
        before_vectors = {k: p.payload for k, p in vs.points.items() if p.payload["document_id"] == other}
        assert before_files and before_vectors

        with db.session_factory() as s:
            if statuses[target] == "PROCESSING":  # pragma: no cover - target is never PROCESSING
                pytest.fail("target must be deletable")
            delete_document(s, target, registry=DeletionRegistry(), vector_store=vs, data_dir=data)

        with db.engine.connect() as c:
            for t in tables:
                assert _rows(c, t, target) == [], f"rows left in {t}"
                assert _rows(c, t, other) == before_rows[t], f"{t} changed for the other document"
            assert c.execute(text("SELECT COUNT(*) FROM documents WHERE id = :d"), {"d": target}).scalar() == 0
            assert tuple(c.execute(text("SELECT * FROM documents WHERE id = :d"), {"d": other}).one()) == before_docs
            for (name,) in c.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE '%fts5%'")):
                n = c.execute(text(f'SELECT COUNT(*) FROM "{name}"')).scalar()
                assert n == chunks, f"FTS table {name} holds rows other than the remaining document's chunks"
                # An external-content COUNT(*) reads the content table; the docsize shadow table holds the
                # rows the index itself still knows about (one per indexed chunk).
                idx = c.execute(text(f'SELECT COUNT(*) FROM "{name}_docsize"')).scalar()
                assert idx == chunks, f"FTS index {name} still indexes deleted chunks"
        assert _tree(data, target) == {}
        assert not (data / "processed" / target).exists()
        assert not any(p.payload["document_id"] == target for p in vs.points.values())
        assert {k: p.payload for k, p in vs.points.items()} == before_vectors
        assert _tree(data, other) == before_files


# Feature: documind-ai, Property 5: Deleting a document leaves no trace of it and no effect on others
# **Validates: Requirements 2.6, 2.7, 20.9**
@settings(max_examples=100, deadline=None)
@given(st.just(None))
def test_every_document_id_table_cascades_on_delete(_):
    db = new_test_db()
    tables = _child_tables(db.engine)
    assert tables
    insp = inspect(db.engine)
    for t in tables:
        fks = [fk for fk in insp.get_foreign_keys(t) if fk["constrained_columns"] == ["document_id"]]
        assert fks, f"{t}.document_id has no foreign key"
        for fk in fks:
            assert fk["referred_table"] == "documents"
            assert (fk.get("options") or {}).get("ondelete", "").upper() == "CASCADE", f"{t} lacks ON DELETE CASCADE"
