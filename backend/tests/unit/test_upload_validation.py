"""Unit tests for upload streaming and validation (task 15.4)."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.errors import (
    EmptyFileError,
    FileTooLargeError,
    PdfCorruptError,
    PdfEncryptedError,
    PdfTooManyPagesError,
    UnsupportedFileTypeError,
)
from app.services.upload_service import stream_to_temp, validate_upload
from tests.fixtures.fakes import make_pdf_bytes

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
JPG = b"\xff\xd8\xff\xe0" + b"x" * 20


def settings(tmp_path, mb=25, pages=100):
    return SimpleNamespace(DATA_DIR=tmp_path, MAX_UPLOAD_MB=mb, MAX_PDF_PAGES=pages)


def tmp_files(tmp_path):
    d = tmp_path / "tmp"
    return list(d.iterdir()) if d.exists() else []


def run(tmp_path, data, name, **kw):
    return validate_upload(io.BytesIO(data), name, settings(tmp_path, **kw))


def test_valid_files_keep_temp_and_report_metadata(tmp_path):
    pdf = make_pdf_bytes(3)
    v = run(tmp_path, pdf, "A.PDF")
    assert (v.ext, v.mime_type, v.page_count, v.size) == ("pdf", "application/pdf", 3, len(pdf))
    assert v.sha256 == hashlib.sha256(pdf).hexdigest() and v.path.read_bytes() == pdf
    for data, name, mime in ((PNG, "a.png", "image/png"), (JPG, "a.jpeg", "image/jpeg")):
        r = run(tmp_path, data, name)
        assert r.mime_type == mime and r.page_count is None


@pytest.mark.parametrize("name", [None, ""])
def test_missing_filename(tmp_path, name):
    with pytest.raises(EmptyFileError):
        run(tmp_path, b"abc", name)


def test_unsupported_extension(tmp_path):
    with pytest.raises(UnsupportedFileTypeError) as ei:
        run(tmp_path, b"abc", "x.exe")
    assert ei.value.code == "UNSUPPORTED_FILE_TYPE" and "pdf" in ei.value.message
    assert tmp_files(tmp_path) == []


def test_empty_file(tmp_path):
    with pytest.raises(EmptyFileError) as ei:
        run(tmp_path, b"", "x.pdf")
    assert ei.value.code == "EMPTY_FILE" and tmp_files(tmp_path) == []


def test_sniff_mismatch_and_unknown(tmp_path):
    for data, name in ((PNG, "x.pdf"), (b"plain text", "x.png"), (JPG, "x.png")):
        with pytest.raises(UnsupportedFileTypeError):
            run(tmp_path, data, name)
    assert tmp_files(tmp_path) == []


def test_oversize_stops_reading_at_limit_and_removes_temp(tmp_path):
    class Counting(io.BytesIO):
        total = 0

        def read(self, n=-1):
            out = super().read(n)
            Counting.total += len(out)
            return out

    limit = 2 * 1024 * 1024
    src = Counting(b"%PDF-" + b"0" * (10 * 1024 * 1024))
    with pytest.raises(FileTooLargeError) as ei:
        stream_to_temp(src, tmp_path / "tmp", limit)
    assert ei.value.code == "FILE_TOO_LARGE" and "2 MB" in ei.value.message
    assert Counting.total == limit + 1
    assert tmp_files(tmp_path) == []


def test_exactly_at_limit_is_accepted(tmp_path):
    t = stream_to_temp(io.BytesIO(b"a" * 1024), tmp_path / "tmp", 1024)
    assert t.size == 1024 and t.path.exists()


def test_file_too_large_through_validate(tmp_path):
    with pytest.raises(FileTooLargeError) as ei:
        run(tmp_path, b"%PDF-" + b"0" * (1024 * 1024 + 1), "x.pdf", mb=1)
    assert "1 MB" in ei.value.message and tmp_files(tmp_path) == []


def test_encrypted_and_corrupt_pdfs(tmp_path):
    with pytest.raises(PdfEncryptedError) as ei:
        run(tmp_path, (FIXTURES / "encrypted_user_password.pdf").read_bytes(), "e.pdf")
    assert ei.value.code == "PDF_ENCRYPTED"
    with pytest.raises(PdfCorruptError) as ei:
        run(tmp_path, b"%PDF-1.7 garbage", "c.pdf")
    assert ei.value.code == "PDF_CORRUPT"
    assert tmp_files(tmp_path) == []


def test_page_limit_comes_from_setting_and_message_has_limit_and_count(tmp_path):
    run(tmp_path, make_pdf_bytes(3), "ok.pdf", pages=3)
    with pytest.raises(PdfTooManyPagesError) as ei:
        run(tmp_path, make_pdf_bytes(4), "big.pdf", pages=3)
    assert ei.value.code == "PDF_TOO_MANY_PAGES"
    assert "3" in ei.value.message and "4" in ei.value.message
    assert len(tmp_files(tmp_path)) == 1  # only the accepted upload's temp file remains
