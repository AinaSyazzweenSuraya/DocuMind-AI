"""Property test for the upload acceptance rule (design Property 1, Req 1.1, 1.2, 1.3, 1.7)."""
from __future__ import annotations

import io
import tempfile
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from hypothesis import given, settings, strategies as st

from app.core.errors import EmptyFileError, UnsupportedFileTypeError
from app.services.upload_service import validate_upload

pytestmark = pytest.mark.property

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
MIME = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}


@lru_cache(maxsize=None)
def _pdf(pages: int) -> bytes:
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _content(kind: str, pages: int, tail: bytes) -> bytes:
    """Valid-looking content for a kind: a real PDF, or magic bytes plus arbitrary payload."""
    if kind == "pdf":
        return _pdf(pages)
    return (PNG_MAGIC if kind == "png" else JPEG_MAGIC) + tail


def _case(s: str) -> st.SearchStrategy[str]:
    return st.tuples(*[st.sampled_from([c.lower(), c.upper()]) for c in s]).map("".join)


supported_ext = st.sampled_from(sorted(MIME)).flatmap(_case)
unsupported_ext = st.one_of(
    st.sampled_from(["txt", "gif", "docx", "exe", "tiff", "bmp", "webp", "html", ""]),
    st.from_regex(r"[a-z0-9]{1,6}", fullmatch=True).filter(lambda e: e not in MIME),
)
stems = st.from_regex(r"[A-Za-z0-9_ -]{1,12}", fullmatch=True)
tails = st.binary(max_size=64)
kinds = st.sampled_from(["pdf", "png", "jpg"])


def _run(data: bytes, filename: str):
    """Call validate_upload in a fresh temp DATA_DIR; return (result|exception, leftover temp files)."""
    with tempfile.TemporaryDirectory() as d:
        settings_obj = SimpleNamespace(DATA_DIR=Path(d), MAX_UPLOAD_MB=5, MAX_PDF_PAGES=10)
        try:
            outcome = validate_upload(io.BytesIO(data), filename, settings_obj)
            exists = outcome.path.exists()
            leftovers = [p for p in (Path(d) / "tmp").glob("*") if p != outcome.path]
            return outcome, exists, leftovers
        except Exception as exc:  # noqa: BLE001 - the property inspects the error type
            leftovers = list((Path(d) / "tmp").glob("*")) if (Path(d) / "tmp").exists() else []
            return exc, False, leftovers


# Feature: documind-ai, Property 1: Upload acceptance matches the type and emptiness rule exactly
@settings(max_examples=100, deadline=None)
@given(
    stem=stems,
    ext=supported_ext,
    pages=st.integers(min_value=1, max_value=3),
    tail=tails,
)
def test_supported_nonempty_matching_content_is_accepted(stem, ext, pages, tail):
    kind = "pdf" if ext.lower() == "pdf" else ("png" if ext.lower() == "png" else "jpg")
    data = _content(kind, pages, tail)
    outcome, exists, leftovers = _run(data, f"{stem}.{ext}")
    assert not isinstance(outcome, Exception), repr(outcome)
    assert outcome.mime_type == MIME[ext.lower()]
    assert outcome.size == len(data) and exists and leftovers == []


# Feature: documind-ai, Property 1: Upload acceptance matches the type and emptiness rule exactly
@settings(max_examples=100, deadline=None)
@given(stem=stems, ext=supported_ext)
def test_empty_file_is_rejected(stem, ext):
    outcome, _, leftovers = _run(b"", f"{stem}.{ext}")
    assert isinstance(outcome, EmptyFileError) and leftovers == []


# Feature: documind-ai, Property 1: Upload acceptance matches the type and emptiness rule exactly
@settings(max_examples=100, deadline=None)
@given(stem=stems, ext=unsupported_ext, kind=kinds, pages=st.integers(1, 2), tail=tails)
def test_unsupported_extension_is_rejected(stem, ext, kind, pages, tail):
    name = f"{stem}.{ext}" if ext else stem
    outcome, _, leftovers = _run(_content(kind, pages, tail), name)
    assert isinstance(outcome, UnsupportedFileTypeError) and leftovers == []


# Feature: documind-ai, Property 1: Upload acceptance matches the type and emptiness rule exactly
@settings(max_examples=100, deadline=None)
@given(
    stem=stems,
    ext=supported_ext,
    kind=kinds,
    pages=st.integers(1, 2),
    tail=tails,
)
def test_content_must_match_extension(stem, ext, kind, pages, tail):
    expected = MIME[ext.lower()]
    actual = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg"}[kind]
    data = _content(kind, pages, tail)
    outcome, _, leftovers = _run(data, f"{stem}.{ext}")
    if actual == expected:
        assert not isinstance(outcome, Exception), repr(outcome)
    else:
        assert isinstance(outcome, UnsupportedFileTypeError) and leftovers == []


# Feature: documind-ai, Property 1: Upload acceptance matches the type and emptiness rule exactly
@settings(max_examples=100, deadline=None)
@given(stem=stems, ext=supported_ext, junk=st.binary(min_size=1, max_size=64))
def test_unrecognised_content_is_rejected(stem, ext, junk):
    if junk.startswith((b"%PDF-", JPEG_MAGIC, PNG_MAGIC)):
        junk = b"x" + junk
    outcome, _, leftovers = _run(junk, f"{stem}.{ext}")
    assert isinstance(outcome, UnsupportedFileTypeError) and leftovers == []
