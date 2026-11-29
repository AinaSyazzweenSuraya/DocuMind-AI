"""Unit tests for page rendering and image loading (task 13.2; Req 3.1, 3.6)."""
from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from app.services.preprocessing import render
from app.services.preprocessing.render import load_image, render_page, render_pdf_pages
from tests.fixtures.fakes import make_pdf_bytes

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_n_pages_give_n_images_in_order(tmp_path):
    p = tmp_path / "five.pdf"
    p.write_bytes(make_pdf_bytes(5))
    pages = list(render_pdf_pages(p))
    assert len(pages) == 5
    assert all(isinstance(i, Image.Image) and i.mode == "RGB" for i in pages)

    pdf = pdfium.PdfDocument(FIXTURES / "sample_3_pages.pdf")
    try:
        direct = [render_page(pdf, i) for i in range(3)]
    finally:
        pdf.close()
    assert [i.tobytes() for i in direct] == [
        i.tobytes() for i in render_pdf_pages(FIXTURES / "sample_3_pages.pdf")
    ]


def test_renders_at_300_dpi():
    pdf = pdfium.PdfDocument(FIXTURES / "sample_3_pages.pdf")
    try:
        w_pt, h_pt = pdf[0].get_size()
        img = render_page(pdf, 0)
    finally:
        pdf.close()
    assert abs(img.width - w_pt * 300 / 72) <= 1
    assert abs(img.height - h_pt * 300 / 72) <= 1


def test_oversized_page_respects_cap(monkeypatch):
    monkeypatch.setattr(render, "MAX_RENDER_SIDE_PX", 500)
    pdf = pdfium.PdfDocument(FIXTURES / "sample_3_pages.pdf")
    try:
        img = render_page(pdf, 0)
    finally:
        pdf.close()
    assert max(img.size) <= 500


def test_text_layer_pdf_is_rendered_as_image(tmp_path):
    p = tmp_path / "text.pdf"
    p.write_bytes(make_pdf_bytes(1))
    pdf = pdfium.PdfDocument(p)
    try:
        assert pdf[0].get_textpage().get_text_range().strip()  # has a text layer
        img = render_page(pdf, 0)
    finally:
        pdf.close()
    assert isinstance(img, Image.Image)
    assert img.getextrema() != ((255, 255),) * 3  # glyphs were rasterized


def test_lock_released_after_render_generator():
    list(render_pdf_pages(FIXTURES / "sample_3_pages.pdf"))
    assert not render.PDFIUM_LOCK._is_owned()  # type: ignore[attr-defined]


@pytest.mark.parametrize("fmt,name", [("PNG", "a.png"), ("JPEG", "a.jpg")])
def test_load_image_single_rgb_page(tmp_path, fmt, name):
    p = tmp_path / name
    Image.new("L", (40, 30), 128).save(p, fmt)
    img = load_image(p)
    assert img.mode == "RGB" and img.size == (40, 30)


def test_load_image_rejects_other_formats(tmp_path):
    p = tmp_path / "a.gif"
    Image.new("P", (5, 5)).save(p, "GIF")
    with pytest.raises(ValueError):
        load_image(p)
