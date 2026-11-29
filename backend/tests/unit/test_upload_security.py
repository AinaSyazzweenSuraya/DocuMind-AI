"""Unit tests for upload security helpers (task 15.3)."""
import hashlib
import re

from app.core.security import (
    EXT_TO_MIME,
    StreamingHasher,
    new_storage_name,
    sanitize_filename,
    sha256_chunks,
    sniff_mime,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"rest"


def test_sanitize_strips_separators_and_traversal():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\dir\\file.pdf") == "file.pdf"
    assert sanitize_filename("a..b.pdf") == "ab.pdf"
    assert sanitize_filename("..") == ""


def test_sanitize_non_ascii_kept_and_control_removed():
    assert sanitize_filename("résumé_日本.pdf") == "résumé_日本.pdf"
    assert sanitize_filename("a\x00b\r\n\t.pdf") == "ab.pdf"


def test_sanitize_long_name_capped_keeps_extension():
    out = sanitize_filename("x" * 300 + ".pdf")
    assert len(out) == 255 and out.endswith(".pdf")
    assert len(sanitize_filename("y" * 300)) == 255


def test_sniff_each_type_and_unknown():
    assert sniff_mime(b"%PDF-1.7") == "application/pdf"
    assert sniff_mime(b"\xff\xd8\xff\xe0") == "image/jpeg"
    assert sniff_mime(PNG) == "image/png"
    assert sniff_mime(b"GIF89a") is None
    assert sniff_mime(b"") is None


def test_sniff_mismatch_with_extension():
    assert sniff_mime(PNG) != EXT_TO_MIME["pdf"]
    assert EXT_TO_MIME["jpg"] == EXT_TO_MIME["jpeg"] == "image/jpeg"


def test_storage_name_is_uuid_and_unique():
    a, b = new_storage_name("pdf"), new_storage_name(".PNG")
    assert re.fullmatch(r"[0-9a-f-]{36}\.pdf", a)
    assert b.endswith(".png") and a != b


def test_hash_deterministic_and_chunk_independent():
    data = b"hello world" * 1000
    expected = hashlib.sha256(data).hexdigest()
    assert sha256_chunks([data]) == expected
    assert sha256_chunks(data[i:i + 7] for i in range(0, len(data), 7)) == expected
    h = StreamingHasher()
    h.update(data)
    assert h.hexdigest() == expected and h.size == len(data)