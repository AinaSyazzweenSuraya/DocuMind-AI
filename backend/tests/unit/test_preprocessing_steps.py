"""Unit tests for the preprocessing steps and page variants (task 13.3)."""

from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
from PIL import Image

from app.services.preprocessing import steps
from tests.fixtures.fakes import make_png_bytes

SETTINGS = SimpleNamespace(OCR_MAX_SIDE_PX=2600)


def _text_page(width: int = 600, height: int = 400, angle: float = 0.0) -> np.ndarray:
    page = np.full((height, width), 255, np.uint8)
    for row in range(60, height - 60, 40):
        page[row : row + 12, 60 : width - 60] = 20
    return steps.rotate(page, angle) if angle else page


def _rgb_gradient(width: int = 300, height: int = 200) -> np.ndarray:
    ramp = np.linspace(40, 215, width).astype(np.uint8)
    red = np.tile(ramp, (height, 1))
    return np.stack([red, np.full_like(red, 90), red[:, ::-1]], axis=2)


def test_to_gray_and_png_bytes_input() -> None:
    rgb = _rgb_gradient()
    assert steps.to_gray(rgb).shape == rgb.shape[:2]
    png = Image.open(io.BytesIO(make_png_bytes(16, 8, -1)))
    assert steps.preprocess_page(png, SETTINGS).ocr.size == (16, 8)


def test_resize_caps_and_never_upscales() -> None:
    big = np.zeros((1000, 5200), np.uint8)
    out = steps.resize_to_cap(big, 2600)
    assert out.shape == (500, 2600)
    small = np.zeros((100, 200), np.uint8)
    assert steps.resize_to_cap(small, 2600) is small


def test_threshold_is_binary_and_clahe_keeps_shape() -> None:
    gray = steps.to_gray(_rgb_gradient())
    assert set(np.unique(steps.threshold(gray))) <= {0, 255}
    assert steps.clahe(gray).shape == gray.shape
    assert steps.denoise(gray).shape == gray.shape


def test_clahe_luminance_keeps_color_channels() -> None:
    out = steps.clahe_luminance(_rgb_gradient())
    assert out.shape == (200, 300, 3)
    assert not np.array_equal(out[:, :, 0], out[:, :, 1])


def test_estimate_and_deskew_straighten_a_skewed_page() -> None:
    skewed = _text_page(angle=4.0)
    angle = steps.estimate_skew(skewed)
    assert abs(abs(angle) - 4.0) < 1.0
    assert abs(steps.estimate_skew(steps.deskew(skewed, angle))) < 1.0
    assert steps.estimate_skew(np.full((50, 50), 255, np.uint8)) == 0.0


def test_pipeline_call_order(monkeypatch) -> None:
    calls: list[str] = []
    for name in ("to_gray", "resize_to_cap", "clahe", "denoise", "deskew", "threshold"):
        original = getattr(steps, name)

        def spy(*args, _n=name, _f=original, **kwargs):
            calls.append(_n)
            return _f(*args, **kwargs)

        monkeypatch.setattr(steps, name, spy)
    steps.preprocess_page(Image.fromarray(_text_page()), SETTINGS)
    assert calls == ["to_gray", "resize_to_cap", "clahe", "denoise", "deskew", "threshold"]


def test_skew_estimated_once(monkeypatch) -> None:
    count = {"n": 0}
    original = steps.estimate_skew

    def counting(gray):
        count["n"] += 1
        return original(gray)

    monkeypatch.setattr(steps, "estimate_skew", counting)
    steps.preprocess_page(Image.fromarray(_rgb_gradient()), SETTINGS)
    assert count["n"] == 1


def test_ocr_image_capped_and_display_full_size() -> None:
    page = Image.fromarray(np.full((300, 3000, 3), 255, np.uint8))
    images = steps.preprocess_page(page, SimpleNamespace(OCR_MAX_SIDE_PX=1000))
    assert images.ocr.size == (1000, 100)
    assert images.display.size == (3000, 300)
    small = steps.preprocess_page(Image.fromarray(_text_page()), SETTINGS)
    assert small.ocr.size == (600, 400)


def test_display_keeps_gray_levels_and_color_while_ocr_is_binary() -> None:
    images = steps.preprocess_page(Image.fromarray(_rgb_gradient()), SETTINGS)
    assert len(np.unique(np.asarray(images.ocr))) <= 2
    assert images.display.mode == "RGB"
    assert len(np.unique(steps.to_gray(np.asarray(images.display)))) > 2
