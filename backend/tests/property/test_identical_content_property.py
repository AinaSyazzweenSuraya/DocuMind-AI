"""Property test for identical upload content (design Property 2, Req 1.5, 1.6)."""
from __future__ import annotations

import io
import tempfile
import threading
from pathlib import Path

import pytest
from alembic import command
from hypothesis import given, settings, strategies as st
from PIL import Image

from app.config import Settings
from app.db.session import create_db_engine, make_session_factory
from app.models.document import Document
from app.services import upload_service
from tests.fixtures.db import make_alembic_config

pytestmark = pytest.mark.property


def _png(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


png_bytes = st.builds(
    _png,
    st.integers(1, 24),
    st.integers(1, 24),
    st.tuples(st.integers(0, 255), st.integers(0, 255), st.integers(0, 255)),
)
names = st.from_regex(r"[A-Za-z0-9_-]{1,12}\.(png|PNG)", fullmatch=True)


# Feature: documind-ai, Property 2: Identical file content always yields the same document
@settings(max_examples=100, deadline=None)
@given(data=png_bytes, filenames=st.lists(names, min_size=2, max_size=4))
def test_identical_content_yields_one_document_under_concurrency(data, filenames):
    """**Validates: Requirements 1.5, 1.6**"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        engine = create_db_engine(f"sqlite:///{(root / 'test.db').as_posix()}", 5000)
        try:
            with engine.connect() as conn:
                command.upgrade(make_alembic_config(conn), "head")
                conn.commit()
            factory = make_session_factory(engine)
            settings_ = Settings(
                _env_file=None,
                DATABASE_URL="sqlite:///:memory:",
                OLLAMA_BASE_URL="http://localhost:11434",
                OLLAMA_MODEL="m",
                EMBEDDING_MODEL="e",
                CORS_ALLOWED_ORIGINS="http://localhost:5173",
                QDRANT_LOCAL_PATH=root / "q",
                DATA_DIR=root,
            )

            results: list = [None] * len(filenames)
            errors: list = []
            barrier = threading.Barrier(len(filenames))

            def attempt(i: int) -> None:
                try:
                    validated = upload_service.validate_upload(io.BytesIO(data), filenames[i], settings_)
                    barrier.wait(timeout=30)
                    with factory() as session:
                        res = upload_service.store_upload(session, validated, filenames[i], settings_)
                        results[i] = (res.document.id, res.duplicate)
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=attempt, args=(i,)) for i in range(len(filenames))]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=60)
            assert not errors, errors

            # Exactly one creation; every other attempt returns the same document as a duplicate.
            assert sum(1 for _, dup in results if not dup) == 1
            assert len({doc_id for doc_id, _ in results}) == 1

            with factory() as session:
                docs = session.query(Document).all()
                assert len(docs) == 1 and docs[0].id == results[0][0]
                stored = docs[0].file_path
            assert (root / stored).is_file()
            assert len(list((root / "uploads").iterdir())) == 1
            assert list((root / "tmp").iterdir()) == []

            # A later sequential re-upload of the same bytes is still a duplicate of the same document.
            validated = upload_service.validate_upload(io.BytesIO(data), "later.png", settings_)
            with factory() as session:
                again = upload_service.store_upload(session, validated, "later.png", settings_)
                assert again.duplicate is True and again.document.id == results[0][0]
            assert list((root / "tmp").iterdir()) == []
        finally:
            engine.dispose()
