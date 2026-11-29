"""PDF inspection (and, in task 13.2, rendering) with pypdfium2 (design 4.2)."""
from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

# PDFium is not thread-safe: upload page counting and worker rendering share this lock.
PDFIUM_LOCK = threading.RLock()

# PDFium FPDF_ERR_PASSWORD, recorded in docs/spikes/pypdfium2-encrypted-pdf.md (pypdfium2 5.15.2).
_PDFIUM_ERR_PASSWORD = 4

RENDER_DPI = 300
MAX_RENDER_SIDE_PX = 5000  # memory guard for oversized pages (design 4.2)
_PDF_POINTS_PER_INCH = 72
_IMAGE_FORMATS = {"JPEG", "PNG"}


class PdfRejected(Exception):
    """Base class for a PDF that is rejected at inspection."""


class PdfEncrypted(PdfRejected):
    """The PDF needs a password to be opened."""


class PdfCorrupt(PdfRejected):
    """The PDF is corrupt, unreadable or has no pages."""


def classify_pdfium_error(exc: Exception) -> type[PdfRejected]:
    """Spike OI-50 rule: PdfiumError with err_code == 4 is encrypted; anything else is corrupt.

    Matches on err_code, never on the message. The file is opened with no password.
    """
    if isinstance(exc, pdfium.PdfiumError) and getattr(exc, "err_code", None) == _PDFIUM_ERR_PASSWORD:
        return PdfEncrypted
    return PdfCorrupt


@dataclass(frozen=True)
class PdfInfo:
    page_count: int


def inspect_pdf(path: Path) -> PdfInfo:
    """Return the page count, or raise PdfEncrypted / PdfCorrupt (Req 1.9, 1.10)."""
    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(path)
        except Exception as exc:
            raise classify_pdfium_error(exc)(str(exc)) from exc
        try:
            try:
                count = len(pdf)
            except Exception as exc:
                raise PdfCorrupt(str(exc)) from exc
            if count < 1:
                raise PdfCorrupt("no pages")
            return PdfInfo(page_count=count)
        finally:
            pdf.close()

def render_page(pdf: pdfium.PdfDocument, index: int) -> Image.Image:
    """Rasterize one page at 300 DPI, long side capped at MAX_RENDER_SIDE_PX (Req 3.1).

    Always renders the page as an image; any embedded text layer is ignored (OI-22).
    The page is closed after use.
    """
    with PDFIUM_LOCK:
        page = pdf[index]
        try:
            w_pt, h_pt = page.get_size()
            scale = min(
                RENDER_DPI / _PDF_POINTS_PER_INCH,
                MAX_RENDER_SIDE_PX / max(w_pt, h_pt),
            )
            return page.render(scale=scale).to_pil().convert("RGB")
        finally:
            page.close()


def render_pdf_pages(path: Path) -> Iterator[Image.Image]:
    """Yield the pages of a PDF one at a time, in order from page 1 (Req 3.1).

    PDFIUM_LOCK is held only while PDFium is used, never across a yield.
    """
    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(path)
        count = len(pdf)
    try:
        for index in range(count):
            yield render_page(pdf, index)
    finally:
        with PDFIUM_LOCK:
            pdf.close()


def load_image(path: Path) -> Image.Image:
    """Load a JPG or PNG file as a single RGB page (Req 3.6)."""
    with Image.open(path) as img:
        if img.format not in _IMAGE_FORMATS:
            raise ValueError(f"unsupported image format: {img.format}")
        img.load()
        return img.convert("RGB")
