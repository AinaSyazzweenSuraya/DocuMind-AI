"""Property 32: Filename sanitization never leaks user input into the storage path (Req 22.3, 22.4)."""
import re
import tempfile
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.security import new_storage_name, sanitize_filename
from app.services.upload_service import ValidatedUpload, store_upload
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

_PIECES = st.sampled_from(
    ["..", "../", "..\\", "/", "\\", "a", "b.pdf", ".pdf", "\x00", "\n", "\t", "\u202e", "é", "日本", "😀", " ", "C:\\", "~"]
)
filenames = st.one_of(
    st.text(max_size=400),
    st.lists(_PIECES, max_size=40).map("".join),
    st.tuples(st.lists(_PIECES, max_size=10).map("".join), st.integers(240, 600)).map(
        lambda t: t[0] + "x" * t[1] + ".pdf"
    ),
)

_STORAGE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.pdf$")


def _check_display(display: str) -> None:
    assert "/" not in display and "\\" not in display
    assert ".." not in display
    assert len(display) <= 255
    assert not any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in display)


# Feature: documind-ai, Property 32: Filename sanitization never leaks user input into the storage path
# **Validates: Requirements 22.3, 22.4**
@settings(max_examples=100, deadline=None)
@given(name=filenames)
def test_sanitized_display_name_is_safe(name):
    _check_display(sanitize_filename(name))
    assert _STORAGE.match(new_storage_name("pdf"))


# Feature: documind-ai, Property 32: Filename sanitization never leaks user input into the storage path
# **Validates: Requirements 22.3, 22.4**
@settings(max_examples=100, deadline=None)
@given(name=filenames)
def test_store_upload_uses_server_generated_path(name):
    db = new_test_db()
    try:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td).resolve()
            tmp = data_dir / "incoming.bin"
            tmp.write_bytes(b"%PDF-1.4 payload")
            validated = ValidatedUpload(
                path=tmp, size=16, sha256="a" * 64, ext="pdf", mime_type="application/pdf", page_count=1
            )
            settings_obj = SimpleNamespace(DATA_DIR=data_dir)
            with db.session_factory() as s:
                doc = store_upload(s, validated, name, settings_obj).document
                stored = doc.file_path
                display = doc.original_filename

            assert re.match(r"^uploads/", stored)
            assert _STORAGE.match(stored.split("/", 1)[1])
            _check_display(display)
            files = [p for p in data_dir.rglob("*") if p.is_file()]
            assert [p.relative_to(data_dir).as_posix() for p in files] == [stored]
    finally:
        db.engine.dispose()
