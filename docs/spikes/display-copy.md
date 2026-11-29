# Spike 1.10: display-copy evaluation (OI-51)

## Decision

**Keep a separate display copy.** Task 13.3/13.4 write both `<page>_ocr.png` (binarized OCR input) and `<page>_display.png` (contrast + deskew, colors kept, never binarized). Req 3.3 and 3.7 to 3.11 stay as written. No amendment to `docs/decisions.md` is needed.

## Setup

- Venv `backend\.venv-spike`: Python 3.11, pypdfium2 5.15.2, opencv-contrib-python 4.10.0.84 (already installed, nothing added), paddleocr 3.7.0, paddlepaddle 3.3.1.
- Fixture: page 1 of `backend/tests/fixtures/sample_3_pages.pdf`, rendered at 300 DPI (2480x3509 px, 0.13 s).
- Synthetic variants derived from the render with OpenCV: **clean**, **skewed** (rotated 4 degrees), **low-contrast** (gray values scaled to 0.25x plus offset 150).
- OCR-input pipeline: grayscale, resize long side to 2600 (INTER_AREA), CLAHE, fastNlMeansDenoising, deskew (minAreaRect angle on Otsu mask), Otsu threshold.
- Display pipeline: CLAHE on the L channel (Lab), deskew with the same angle, full resolution, color kept.
- PaddleOCR: `PP-OCRv5_mobile_det` + `en_PP-OCRv5_mobile_rec`, `enable_mkldnn=False`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`. 3 pages x 2 variants = 6 OCR runs.
- The script was throwaway (`display_copy_spike.py`) and was deleted after the run.

## Results

| Page | Estimated skew | OCR PNG | Display PNG | OCR gray levels | Display gray levels | OCR prep time | Display prep time | Text similarity (OCR vs display) |
|---|---|---|---|---|---|---|---|---|
| clean | 0.14 deg | 17 KB | 137 KB | 2 | 256 | 1.14 s | 0.39 s | 1.0000 |
| skewed | -3.92 deg (true 4) | 17 KB | 156 KB | 2 | 256 | 2.87 s | 0.17 s | 1.0000 |
| low-contrast | 0.0 deg | 17 KB | 104 KB | 2 | 67 | 2.46 s | 0.19 s | 0.9877 |

The first prep time includes OpenCV warm-up. The OCR variant is slower to prepare mainly because of denoising.

- **Readability.** The OCR image is pure black/white at 1837x2600. The display image keeps full resolution, anti-aliased strokes and the original colors, so a person sees the page as scanned. Binarization at this size removes all gray edge pixels, so thin strokes look jagged. On this clean synthetic text the dark-pixel fraction is nearly identical (0.0031 vs 0.0030), so no whole-stroke loss was measured. Real scans with stamps, shading or faint ink would lose more, and the synthetic fixtures cannot show that.
- **File size.** OCR PNG is about 17 KB. Display PNG is 104 to 156 KB, about 6 to 9 times larger. Both are small for a PNG of a page, so storing both costs about 0.15 MB per page.
- **Time cost.** The display variant adds 0.2 to 0.4 s per page on top of the OCR preprocessing. The estimated skew angle is computed once and reused.
- **OCR differences.** Clean and skewed pages gave identical text in both variants. On the low-contrast page the display variant read "Invoice 000o" instead of "Invoice 0000", so the binarized OCR image was the more accurate input there. The display image was OCR'd 2x slower (about 20 s against about 11 s per page on this CPU) because it is larger. This confirms the OCR-input image is the better engine input and the display image is the better human view, so one image does not serve both well.
- **Deskew.** The estimated angle for the skewed page (-3.92 degrees for a true 4) is accurate enough for both variants.

## Why keep both

1. The binarized OCR image is the best engine input, as the low-contrast page shows.
2. Showing a binarized, downscaled image to a reviewer degrades readability and hides stamps, signatures and faint ink, which matters in the review workflow.
3. The extra cost is small: about 0.15 MB and 0.2 to 0.4 s per page.

## Limitations

One 3-page synthetic fixture (page 1 only for OCR timing), CPU only, single run each. Stroke loss was measured only as a dark-pixel proxy, not on real scans.

## Consequences for tasks

- Task 13.3: implement `PageImages(ocr, display)` with distinct images as in design 4.3.1.
- Task 13.4: write `<page>_ocr.png` and `<page>_display.png`. The `PageImageStore.resolve("display")` fallback to `<page>_ocr.png` is not used by default.
- Property 56 (task 17.11) asserts the two-image behavior, not the single-image fallback.
