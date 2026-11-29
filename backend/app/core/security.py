"""Bearer-token authentication (Req 15.6, 15.7).

When ``API_AUTH_TOKEN`` is configured every protected route needs
``Authorization: Bearer <token>``, whatever the client address (no loopback detection,
forwarded headers are ignored). Missing, malformed and wrong credentials are
indistinguishable. With no token configured nothing is enforced.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
import uuid
from typing import Iterable

from fastapi import Depends, Request

from app.config import Settings
from app.core.errors import AuthRequiredError
from app.dependencies import get_settings


def _unauthorized() -> AuthRequiredError:
    return AuthRequiredError(headers={"WWW-Authenticate": "Bearer"})


def require_auth(request: Request, settings: Settings = Depends(get_settings)) -> None:
    secret = settings.API_AUTH_TOKEN
    if secret is None:
        return
    expected = secret.get_secret_value().encode("utf-8")
    header = request.headers.get("authorization", "")
    scheme, _, presented = header.partition(" ")
    if scheme.lower() != "bearer" or not presented.strip():
        # Still compare so timing does not separate malformed from wrong.
        hmac.compare_digest(expected, expected)
        raise _unauthorized()
    if not hmac.compare_digest(presented.strip().encode("utf-8"), expected):
        raise _unauthorized()


# --- Upload security helpers (Req 1.1, 1.3, 1.5, 22.3, 22.4) ---------------------------

EXT_TO_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}

_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
)

_MAX_FILENAME = 255


def sanitize_filename(name: str | None) -> str:
    """Return a display-only filename: basename, no ``..``, separators or control chars.

    Never used to build a filesystem path; storage names come from ``new_storage_name``.
    """
    if not name:
        return ""
    base = re.split(r"[\\/]", name)[-1]
    base = "".join(
        ch for ch in base if unicodedata.category(ch) not in ("Cc", "Cf", "Cs") 
    )
    base = base.replace("..", "").strip()
    if len(base) > _MAX_FILENAME:
        stem, dot, ext = base.rpartition(".")
        if dot and 0 < len(ext) <= 10:
            base = stem[: _MAX_FILENAME - len(ext) - 1] + "." + ext
        else:
            base = base[:_MAX_FILENAME]
    return base


def sniff_mime(head: bytes) -> str | None:
    """Detect PDF/JPEG/PNG from leading magic bytes; ``None`` when unrecognised."""
    for magic, mime in _MAGIC:
        if head.startswith(magic):
            return mime
    return None


def new_storage_name(ext: str) -> str:
    """Server-generated storage file name ``<uuid4>.<ext>``."""
    return f"{uuid.uuid4()}.{ext.lower().lstrip('.')}"


class StreamingHasher:
    """Incremental SHA-256 that also counts bytes."""

    def __init__(self) -> None:
        self._h = hashlib.sha256()
        self.size = 0

    def update(self, chunk: bytes) -> None:
        self._h.update(chunk)
        self.size += len(chunk)

    def hexdigest(self) -> str:
        return self._h.hexdigest()


def sha256_chunks(chunks: Iterable[bytes]) -> str:
    hasher = StreamingHasher()
    for chunk in chunks:
        hasher.update(chunk)
    return hasher.hexdigest()