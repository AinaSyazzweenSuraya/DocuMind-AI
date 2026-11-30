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


def test_persistent_worker_is_reused_across_pages_and_documents(tmp_path):
    """3-page PDF plus a second document through ONE worker: same pid, one engine initialisation."""
    import time

    import pypdfium2 as pdfium

    pages = []
    for n in (1, 2, 3):
        img = Image.new("RGB", (900, 260), "white")
        ImageDraw.Draw(img).text((30, 40), f"PAGE {n} INVOICE 1000{n}", fill="black", font=ImageFont.load_default(size=48))
        pages.append(img)
    pdf = tmp_path / "three.pdf"
    pages[0].save(pdf, save_all=True, append_images=pages[1:])
    pngs = []
    doc = pdfium.PdfDocument(str(pdf))
    for i in range(len(doc)):
        png = tmp_path / f"p{i + 1}.png"
        doc[i].render(scale=2).to_pil().save(png)
        pngs.append(png)
    second = tmp_path / "second.png"
    _synthetic_png(second)

    engine = PaddleOcrEngine(lang="en", isolate_process=True)
    try:
        start = time.perf_counter()
        engine.prepare()  # model load, outside the per-page timeout (as run_ocr does)
        print("worker startup (model load) s:", round(time.perf_counter() - start, 2))
        timings, pids = [], set()
        for label, path in [(f"pdf p{i + 1}", p) for i, p in enumerate(pngs)] + [("doc2", second)]:
            start = time.perf_counter()
            page = engine.extract_text(path, 1, 30)  # default OCR_PAGE_TIMEOUT_S
            timings.append((label, round(time.perf_counter() - start, 2)))
            assert page.status == "succeeded", (label, page.error_details)
            pids.add(engine.diagnostics()["pid"])
        diag = engine.diagnostics()
        print("per-page timings (s):", timings, "diagnostics:", diag)
        assert len(pids) == 1 and None not in pids
        assert diag["init_count"] == 1 and diag["pages_served"] == 4
    finally:
        engine.shutdown()