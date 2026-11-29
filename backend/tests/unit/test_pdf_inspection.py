"""Unit tests for PDF inspection (task 13.1)."""
from __future__ import annotations

import re
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from app.services.preprocessing import render
from app.services.preprocessing.render import (
    PdfCorrupt,
    PdfEncrypted,
    classify_pdfium_error,
    inspect_pdf,
)
from tests.fixtures.fakes import make_pdf_bytes

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SPIKE = Path(__file__).resolve().parents[3] / "docs" / "spikes" / "pypdfium2-encrypted-pdf.md"


def test_encrypted_fixture_raises_encrypted():
    with pytest.raises(PdfEncrypted):
        inspect_pdf(FIXTURES / "encrypted_user_password.pdf")


def test_truncated_file_raises_corrupt(tmp_path):
    data = (FIXTURES / "sample_3_pages.pdf").read_bytes()
    p = tmp_path / "t.pdf"
    p.write_bytes(data[: len(data) // 2])
    with pytest.raises(PdfCorrupt):
        inspect_pdf(p)


@pytest.mark.parametrize("data", [b"", b"%PDF-1.7", b"garbage" * 50])
def test_empty_and_garbage_raise_corrupt(tmp_path, data):
    p = tmp_path / "g.pdf"
    p.write_bytes(data)
    with pytest.raises(PdfCorrupt):
        inspect_pdf(p)


def test_fixtures_return_their_page_counts():
    assert inspect_pdf(FIXTURES / "sample_3_pages.pdf").page_count == 3
    assert inspect_pdf(FIXTURES / "sample_5_pages.pdf").page_count == 5


def test_generated_pdf_opens_and_returns_count(tmp_path):
    p = tmp_path / "gen.pdf"
    p.write_bytes(make_pdf_bytes(4))
    assert inspect_pdf(p).page_count == 4


def test_owner_password_only_is_accepted_and_renders():
    path = FIXTURES / "owner_password_only.pdf"
    assert inspect_pdf(path).page_count == 3
    pdf = pdfium.PdfDocument(path)
    try:
        img = pdf[0].render(scale=1).to_pil()
        assert img.width > 0 and img.height > 0
    finally:
        pdf.close()


def test_lock_is_held_during_call(monkeypatch):
    held = []
    real = pdfium.PdfDocument

    def spy(*args, **kwargs):
        held.append(render.PDFIUM_LOCK._is_owned())  # type: ignore[attr-defined]
        return real(*args, **kwargs)

    monkeypatch.setattr(render.pdfium, "PdfDocument", spy)
    inspect_pdf(FIXTURES / "sample_3_pages.pdf")
    assert held == [True]
    assert not render.PDFIUM_LOCK._is_owned()  # type: ignore[attr-defined]


def test_document_is_closed(monkeypatch):
    closed = []
    real = pdfium.PdfDocument

    class Spy(real):
        def close(self):
            closed.append(True)
            super().close()

    monkeypatch.setattr(render.pdfium, "PdfDocument", Spy)
    inspect_pdf(FIXTURES / "sample_3_pages.pdf")
    assert closed == [True]


def test_zero_pages_is_corrupt(monkeypatch):
    class Empty:
        def __init__(self, *a, **k):
            pass

        def __len__(self):
            return 0

        def close(self):
            pass

    monkeypatch.setattr(render.pdfium, "PdfDocument", Empty)
    with pytest.raises(PdfCorrupt):
        inspect_pdf(FIXTURES / "sample_3_pages.pdf")


def test_classify_matches_err_code_not_message():
    enc = pdfium.PdfiumError("anything", err_code=4)
    fmt = pdfium.PdfiumError("Incorrect password error", err_code=3)
    assert classify_pdfium_error(enc) is PdfEncrypted
    assert classify_pdfium_error(fmt) is PdfCorrupt
    assert classify_pdfium_error(pdfium.PdfiumError("x")) is PdfCorrupt
    assert classify_pdfium_error(RuntimeError("password")) is PdfCorrupt


def test_spike_file_records_a_rule():
    text = SPIKE.read_text(encoding="utf-8")
    assert re.search(r"err_code\s*==\s*4", text), "spike file records no err_code rule"
    assert "classify_pdfium_error" in text
