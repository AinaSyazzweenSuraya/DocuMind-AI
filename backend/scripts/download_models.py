r"""One-time model download (Req 18.8). Runtime never downloads models.

Run from ``backend/``:  ``.\.venv\Scripts\python.exe scripts\download_models.py``

Downloads the embedding model (``EMBEDDING_MODEL``) and the PaddleOCR detection/recognition models
the app loads at runtime. Refuses to run when ``OFFLINE_MODE=true`` unless ``--allow-online`` (or
``DOCUMIND_ALLOW_MODEL_DOWNLOAD=1``) is given. Offline flags are cleared only in this process.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, MutableMapping

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

OVERRIDE_ENV = "DOCUMIND_ALLOW_MODEL_DOWNLOAD"
# Flags that block downloads; removed from this process's environment only.
_BLOCKING_FLAGS = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK")
_TRUE = {"1", "true", "yes", "on"}


def _is_true(value: str | None, default: bool) -> bool:
    return default if value is None else value.strip().lower() in _TRUE


def _offline_mode(env: Mapping[str, str]) -> bool:
    """OFFLINE_MODE from the environment, else from .env via Settings, else the default (true)."""
    if "OFFLINE_MODE" in env:
        return _is_true(env["OFFLINE_MODE"], True)
    try:
        from app.config import Settings

        return bool(Settings().OFFLINE_MODE)
    except Exception:
        return True


def _embedding_model(env: Mapping[str, str]) -> str:
    if env.get("EMBEDDING_MODEL"):
        return env["EMBEDDING_MODEL"]
    from app.config import Settings

    return Settings().EMBEDDING_MODEL


def _load_embedding(model_name: str) -> Any:
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name)


def _load_ocr(lang: str) -> Any:
    from app.services.ai.paddle_ocr import DEFAULT_DET_MODEL, DEFAULT_EN_REC_MODEL, _build_pipeline

    rec = DEFAULT_EN_REC_MODEL if lang == "en" else None
    return _build_pipeline(lang, DEFAULT_DET_MODEL, rec)


def main(
    argv: list[str] | None = None,
    *,
    env: MutableMapping[str, str] | None = None,
    embedding_loader: Callable[[str], Any] = _load_embedding,
    ocr_loader: Callable[[str], Any] = _load_ocr,
) -> int:
    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(description="Download the embedding and PaddleOCR models once.")
    parser.add_argument("--allow-online", action="store_true", help="run even though OFFLINE_MODE=true")
    args = parser.parse_args(argv)

    allowed = args.allow_online or _is_true(env.get(OVERRIDE_ENV), False)
    if _offline_mode(env) and not allowed:
        print(
            "Refusing to download models: OFFLINE_MODE=true. Re-run with --allow-online "
            f"(or {OVERRIDE_ENV}=1) for this one-time setup.",
            file=sys.stderr,
        )
        return 2

    # Only this process's environment changes; the parent shell and .env are untouched.
    env["OFFLINE_MODE"] = "false"
    for name in _BLOCKING_FLAGS:
        env.pop(name, None)

    try:
        model_name = _embedding_model(env)
        lang = env.get("OCR_LANG") or "en"
        print(f"Downloading embedding model {model_name!r} ...")
        embedding_loader(model_name)
        print(f"Downloading PaddleOCR models (lang={lang!r}) ...")
        ocr_loader(lang)
    except Exception as exc:
        print(f"Model download failed: {exc}", file=sys.stderr)
        return 1
    print("Done. Set OFFLINE_MODE=true for normal operation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
