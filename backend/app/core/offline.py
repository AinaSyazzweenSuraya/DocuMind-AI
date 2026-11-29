"""Offline and telemetry environment flags (Req 18.8, 20.16).

Call ``apply_offline_env`` first in ``main.py``, before importing torch, sentence_transformers or
paddleocr. Explicit values already in the environment are never overridden.
"""
from __future__ import annotations

import os
from typing import Any

# PaddleOCR value recorded by spike 1.9 (docs/spikes/paddleocr-connectivity.md).
PADDLE_SOURCE_CHECK_VAR = "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"
PADDLE_SOURCE_CHECK_VALUE = "True"

OFFLINE_ENV_DEFAULTS: dict[str, str] = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "QDRANT__TELEMETRY_DISABLED": "true",
    PADDLE_SOURCE_CHECK_VAR: PADDLE_SOURCE_CHECK_VALUE,
}


def apply_offline_env(settings: Any) -> None:
    """Set the offline flags with ``setdefault`` when ``settings.OFFLINE_MODE`` is true."""
    if not settings.OFFLINE_MODE:
        return
    for name, value in OFFLINE_ENV_DEFAULTS.items():
        os.environ.setdefault(name, value)
