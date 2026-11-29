"""Property test for page rendering order and count (design Property 6, Req 3.1, 3.2, 3.3)."""
from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st
from PIL import Image

from app.services.preprocessing.page_store import PageImageStore
from app.services.preprocessing.processor import process_document
from app.services.preprocessing.render import RENDER_DPI, render_pdf_pages
from app.services.preprocessing.steps import PageImages
from tests.fixtures.fakes import make_pdf_bytes

pytestmark = pytest.mark.property

_BASE_BOX = b"[0 0 200 200]"


def _pdf_with_widths(widths: list[int]) -> bytes:
    """Synthetic PDF whose page i is ``widths[i]`` points wide (3-digit, so xref offsets hold)."""
    data = make_pdf_bytes(len(widths))
    parts = data.split(_BASE_BOX)
    assert len(parts) == len(widths) + 1
    out = parts[0]
    for w, tail in zip(widths, parts[1:]):
        out += f"[0 0 {w} 200]".encode() + tail
    return out


def _expected_px(width_pt: int) -> int:
    return round(width_pt * RENDER_DPI / 72)


# Distinct widths identify each page, so a reordering is detectable.
page_widths = st.lists(st.integers(100, 199), min_size=1, max_size=4, unique=True)


# Feature: documind-ai, Property 6: Page rendering preserves order and count
@settings(max_examples=100, deadline=None)
@given(widths=page_widths)
def test_pages_rendered_and_stored_in_order_with_full_count(widths):
    n = len(widths)
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        uploads = data_dir / "uploads"
        uploads.mkdir()
        pdf_path = uploads / "a.pdf"
        pdf_path.write_bytes(_pdf_with_widths(widths))

        # Rendering yields exactly N images, page 1 first.
        rendered = list(render_pdf_pages(pdf_path))
        assert len(rendered) == n
        for img, w in zip(rendered, widths):
            assert abs(img.width - _expected_px(w)) <= 1

        # Preprocessing is called once per page, in order; storage keeps the numbering 1..N.
        seen: list[int] = []

        def spy(img: Image.Image, _settings) -> PageImages:
            seen.append(img.width)
            return PageImages(ocr=img, display=img)

        cfg = SimpleNamespace(DATA_DIR=data_dir, OCR_MAX_SIDE_PX=2600, OCR_ENGINE="paddleocr")
        result = process_document(
            None, document_id="doc1", source_rel_path="uploads/a.pdf", is_pdf=True,
            page_count=n, settings=cfg, preprocess=spy,
        )
        assert result.pages_total == n
        assert result.succeeded_pages == list(range(1, n + 1))
        assert not result.failed_pages
        assert [abs(a - b) <= 1 for a, b in zip(seen, map(_expected_px, widths))] == [True] * n
        assert len(seen) == n

        store = PageImageStore(data_dir)
        for page, w in enumerate(widths, start=1):
            for variant in ("ocr", "display"):
                path = store.resolve("doc1", page, variant)
                assert path.is_file()
                with Image.open(path) as stored:
                    assert abs(stored.width - _expected_px(w)) <= 1
        assert not store.resolve("doc1", n + 1, "ocr").exists()
