"""Page image storage layout (design 4.3.1, Req 3.3).

``DATA_DIR/processed/<doc_id>/<page>_ocr.png`` and ``<page>_display.png`` (page is 1-based).
The document, page and variant are recoverable from the path. Every path is resolved under
``DATA_DIR/processed`` only. Per docs/spikes/display-copy.md the display copy is separate,
so ``resolve("display")`` never falls back to the OCR file.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.repositories.documents_repo import PathEscapeError, resolve_under_data_dir

VARIANTS = ("ocr", "display")
PROCESSED_DIR = "processed"
_DOC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_NAME_RE = re.compile(r"^([1-9][0-9]*)_(ocr|display)\.png$")


@dataclass(frozen=True)
class PageImageRef:
    document_id: str
    page: int
    variant: str


class PageImageStore:
    def __init__(self, data_dir: str | Path) -> None:
        self._data_dir = Path(data_dir)

    @staticmethod
    def _check(document_id: str, page: int, variant: str) -> None:
        if not isinstance(document_id, str) or not _DOC_ID_RE.match(document_id):
            raise PathEscapeError("invalid document id")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise PathEscapeError("page must be an integer >= 1")
        if variant not in VARIANTS:
            raise PathEscapeError("invalid variant")

    def relative_path(self, document_id: str, page: int, variant: str) -> str:
        """Path relative to ``DATA_DIR`` (POSIX separators)."""
        self._check(document_id, page, variant)
        return f"{PROCESSED_DIR}/{document_id}/{page}_{variant}.png"

    def resolve(self, document_id: str, page: int, variant: str) -> Path:
        """Absolute path under ``DATA_DIR/processed``; raises PathEscapeError otherwise."""
        rel = self.relative_path(document_id, page, variant)
        path = resolve_under_data_dir(self._data_dir, rel)
        root = (self._data_dir / PROCESSED_DIR).resolve()
        if root not in path.parents:
            raise PathEscapeError("path escapes processed directory")
        return path

    def document_dir(self, document_id: str) -> Path:
        self._check(document_id, 1, "ocr")
        return resolve_under_data_dir(self._data_dir, f"{PROCESSED_DIR}/{document_id}")

    def parse(self, path: str | Path) -> PageImageRef:
        """Recover document, page and variant from a stored path (relative or absolute)."""
        p = Path(path)
        if p.is_absolute():
            try:
                p = p.resolve().relative_to((self._data_dir / PROCESSED_DIR).resolve())
            except ValueError as exc:
                raise PathEscapeError("path is not under the processed directory") from exc
            parts = p.parts
        else:
            parts = p.parts
            if len(parts) == 3 and parts[0] == PROCESSED_DIR:
                parts = parts[1:]
        if len(parts) != 2 or not _DOC_ID_RE.match(parts[0]):
            raise PathEscapeError("not a page image path")
        m = _NAME_RE.match(parts[1])
        if not m:
            raise PathEscapeError("not a page image name")
        return PageImageRef(document_id=parts[0], page=int(m.group(1)), variant=m.group(2))
