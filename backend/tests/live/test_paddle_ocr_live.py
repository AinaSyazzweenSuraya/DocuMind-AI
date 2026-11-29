"""Live PaddleOCR test (task 14.2). Fails, never skips, when PaddleOCR or the models are missing.

Needs the models PP-OCRv5_mobile_det and en_PP-OCRv5_mobile_rec in ~/.paddlex/official_models.
Run: pytest tests/live/test_paddle_ocr_live.py -m live -s
"""

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.services.ai.paddle_ocr import PaddleOcrEngine

pytestmark = pytest.mark.live


def _synthetic_png(path):
    image = Image.new("RGB", (900, 260), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=48)
    draw.text((30, 40), "INVOICE 12345", fill="black", font=font)
    draw.text((30, 140), "Total RM 99.50", fill="black", font=font)
    image.save(path)


def test_paddleocr_is_installed():
    import paddleocr  # noqa: F401 - must fail, not skip


def test_ocr_reads_synthetic_png(tmp_path):
    png = tmp_path / "invoice.png"
    _synthetic_png(png)
    page = PaddleOcrEngine(lang="en", isolate_process=True).extract_text(png, 1, 180)
    print("OCR text:", repr(page.text), "confidence:", page.confidence)
    assert page.status == "succeeded", page.error_details
    assert "INVOICE" in page.text.upper()
    assert "12345" in page.text
    assert page.confidence is not None and page.confidence > 0.5
