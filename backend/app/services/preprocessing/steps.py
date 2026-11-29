"""Pure page preprocessing steps and the two page variants (design 4.3, 4.3.1).

The OCR-input image is: grayscale, resize, contrast (CLAHE), denoise, deskew,
threshold, in exactly that order (Req 3.2). The display image uses contrast on
the luminance and deskew only, keeps the page colors and is never binarized
(Req 3.7, spike docs/spikes/display-copy.md). The skew angle is estimated once
and applied to both variants.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from PIL import Image

_MAX_SKEW_DEG = 15.0
_MIN_SKEW_DEG = 0.1
_MIN_INK_PIXELS = 50


@dataclass(frozen=True)
class PageImages:
    """The two stored variants of one page."""

    ocr: Image.Image
    display: Image.Image


def _to_array(image: Image.Image | np.ndarray) -> np.ndarray:
    if isinstance(image, np.ndarray):
        return image
    if image.mode in ("L", "RGB"):
        return np.asarray(image)
    return np.asarray(image.convert("RGB"))


def _to_pil(array: np.ndarray) -> Image.Image:
    return Image.fromarray(array)


def to_gray(image: np.ndarray) -> np.ndarray:
    """Return a single-channel uint8 image."""
    if image.ndim == 2:
        return image.astype(np.uint8, copy=False)
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def resize_to_cap(image: np.ndarray, max_side_px: int) -> np.ndarray:
    """Scale down so the longest side is at most ``max_side_px``; never upscale."""
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= max_side_px:
        return image
    scale = max_side_px / longest
    new_w = max(1, min(max_side_px, round(width * scale)))
    new_h = max(1, min(max_side_px, round(height * scale)))
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)


def _apply_clahe(gray: np.ndarray) -> np.ndarray:
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)


def clahe(gray: np.ndarray) -> np.ndarray:
    """Contrast-limited adaptive histogram equalization on a gray image."""
    return _apply_clahe(gray)


def clahe_luminance(image: np.ndarray) -> np.ndarray:
    """CLAHE on the luminance only; the colors of an RGB page are kept."""
    if image.ndim == 2:
        return _apply_clahe(image)
    lab = cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2LAB)
    lab[:, :, 0] = _apply_clahe(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def denoise(gray: np.ndarray) -> np.ndarray:
    return cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21)


def estimate_skew(gray: np.ndarray) -> float:
    """Estimate the skew in degrees (counterclockwise positive) of the text.

    Uses the min-area rectangle of the dark (ink) pixels. Returns 0.0 when there
    is too little ink or the estimate is implausible (above 15 degrees).
    """
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    points = cv2.findNonZero(mask)
    if points is None or len(points) < _MIN_INK_PIXELS:
        return 0.0
    angle = float(cv2.minAreaRect(points)[-1])
    if angle > 45.0:
        angle -= 90.0
    elif angle < -45.0:
        angle += 90.0
    # OpenCV reports the rectangle angle clockwise-positive in image space.
    angle = -angle
    if abs(angle) > _MAX_SKEW_DEG:
        return 0.0
    return angle


def rotate(image: np.ndarray, angle: float) -> np.ndarray:
    """Rotate counterclockwise by ``angle`` degrees about the center, white fill."""
    if abs(angle) < _MIN_SKEW_DEG:
        return image
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
    fill: Any = 255 if image.ndim == 2 else (255, 255, 255)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=fill,
    )


def deskew(image: np.ndarray, angle: float) -> np.ndarray:
    """Straighten a page whose text is skewed by ``angle`` (from ``estimate_skew``)."""
    return rotate(image, -angle)


def threshold(gray: np.ndarray) -> np.ndarray:
    """Otsu binarization to 0 and 255."""
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    return binary


def preprocess_page(rendered: Image.Image | np.ndarray, settings: Any) -> PageImages:
    """Produce the OCR-input image and the display image for one rendered page."""
    page = _to_array(rendered)

    # OCR-input image, exactly: grayscale, resize, contrast, denoise, deskew, threshold.
    gray = to_gray(page)
    small = resize_to_cap(gray, int(settings.OCR_MAX_SIDE_PX))
    contrasted = clahe(small)
    denoised = denoise(contrasted)
    angle = estimate_skew(small)  # computed once, reused by the display variant
    straightened = deskew(denoised, angle)
    ocr = threshold(straightened)

    # Display image: contrast on luminance and deskew only, colors kept, no binarization.
    display = rotate(clahe_luminance(page), -angle)
    return PageImages(ocr=_to_pil(ocr), display=_to_pil(display))
