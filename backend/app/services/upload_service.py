"""Upload receipt and validation (design 14.3, Req 1.1, 1.3, 1.5, 1.9, 1.10, 22.3, 22.4).

``stream_to_temp`` copies the upload into ``DATA_DIR/tmp`` in 1 MiB chunks, counting bytes and
hashing as it goes. ``validate_upload`` runs the check order of design 14.3 from the extension
to the PDF page limit. Every rejection removes the temp file, so nothing is stored. On success
the caller owns the temp file (the dedupe check, the move and the insert belong to task 15.5).
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.document import Document
from app.repositories import documents_repo
from app.core.errors import (
    EmptyFileError,
    FileTooLargeError,
    InternalError,
    PdfCorruptError,
    PdfEncryptedError,
    PdfTooManyPagesError,
    UnsupportedFileTypeError,
)
from app.core.security import EXT_TO_MIME, StreamingHasher, new_storage_name, sanitize_filename, sniff_mime
from app.services.preprocessing.render import PdfCorrupt, PdfEncrypted, inspect_pdf

CHUNK_SIZE = 1024 * 1024
_HEAD_BYTES = 16
_SUPPORTED = ", ".join(sorted(EXT_TO_MIME))


@dataclass(frozen=True)
class TempUpload:
    path: Path
    size: int
    sha256: str


@dataclass(frozen=True)
class ValidatedUpload:
    path: Path
    size: int
    sha256: str
    ext: str
    mime_type: str
    page_count: int | None


class UploadFailed(InternalError):
    """Storing the upload failed after validation; nothing was kept (Req 1.8)."""

    default_message = "The upload could not be stored. Please try again."


@dataclass(frozen=True)
class UploadResult:
    document: Document
    duplicate: bool


def store_upload(
    session: Session,
    validated: ValidatedUpload,
    filename: str | None,
    settings,
    enqueue: Callable[[Session, str], object] | None = None,
) -> UploadResult:
    """Persist a validated upload (design 14.3): dedupe, atomic move, insert, optional enqueue.

    ``enqueue(session, document_id)`` runs in the same transaction as the insert; if it raises,
    the row and the stored file are both removed. The session is committed on success.
    """
    tmp = validated.path
    try:
        existing = documents_repo.get_by_hash(session, validated.sha256)
    except Exception as exc:
        _remove(tmp)
        raise UploadFailed() from exc
    if existing is not None:
        _remove(tmp)
        return UploadResult(existing, True)

    stored_rel = f"uploads/{new_storage_name(validated.ext)}"
    try:
        dest = documents_repo.resolve_under_data_dir(settings.DATA_DIR, stored_rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
    except Exception as exc:
        _remove(tmp)
        raise UploadFailed() from exc

    try:
        doc = documents_repo.create(
            session,
            original_filename=sanitize_filename(filename),
            file_path=stored_rel,
            file_hash=validated.sha256,
            mime_type=validated.mime_type,
            file_size=validated.size,
            page_count=validated.page_count,
        )
        if enqueue is not None:
            enqueue(session, doc.id)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        _remove(dest)
        winner = documents_repo.get_by_hash(session, validated.sha256)
        if winner is None:
            raise UploadFailed() from exc
        return UploadResult(winner, True)
    except Exception as exc:
        try:
            session.rollback()
        finally:
            _remove(dest)
        raise UploadFailed() from exc
    return UploadResult(doc, False)


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _source(file: object) -> BinaryIO:
    """Accept a Starlette ``UploadFile`` (its ``.file``) or a plain binary file object."""
    return getattr(file, "file", file)  # type: ignore[return-value]


def stream_to_temp(file: object, tmp_dir: Path, limit: int) -> TempUpload:
    """Stream ``file`` into ``tmp_dir`` and return its path, byte count and SHA-256.

    Never reads more than ``limit + 1`` bytes. When the upload exceeds ``limit`` bytes the temp
    file is deleted and ``FILE_TOO_LARGE`` (naming the limit in MB) is raised.
    """
    src = _source(file)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    path = tmp_dir / f"{uuid.uuid4()}.part"
    hasher = StreamingHasher()
    try:
        with open(path, "wb") as out:
            while True:
                chunk = src.read(min(CHUNK_SIZE, limit + 1 - hasher.size))
                if not chunk:
                    break
                hasher.update(chunk)
                if hasher.size > limit:
                    raise FileTooLargeError(
                        f"The file exceeds the maximum upload size of {limit // (1024 * 1024)} MB."
                    )
                out.write(chunk)
    except BaseException:
        _remove(path)
        raise
    return TempUpload(path=path, size=hasher.size, sha256=hasher.hexdigest())


def validate_upload(file: object, filename: str | None, settings) -> ValidatedUpload:
    """Run the design 14.3 checks up to the PDF page limit; raise the matching ``AppError``."""
    if file is None or not filename:
        raise EmptyFileError()
    ext = os.path.splitext(filename.replace("\\", "/").rsplit("/", 1)[-1])[1].lower().lstrip(".")
    if ext not in EXT_TO_MIME:
        raise UnsupportedFileTypeError(
            f"Unsupported file type. Supported types: {_SUPPORTED}."
        )
    limit_mb = int(settings.MAX_UPLOAD_MB)
    tmp = stream_to_temp(file, Path(settings.DATA_DIR) / "tmp", limit_mb * 1024 * 1024)
    try:
        if tmp.size == 0:
            raise EmptyFileError()
        with open(tmp.path, "rb") as fh:
            sniffed = sniff_mime(fh.read(_HEAD_BYTES))
        if sniffed is None or EXT_TO_MIME[ext] != sniffed:
            raise UnsupportedFileTypeError(
                f"The file content does not match its .{ext} extension. Supported types: {_SUPPORTED}."
            )
        page_count: int | None = None
        if sniffed == "application/pdf":
            try:
                page_count = inspect_pdf(tmp.path).page_count
            except PdfEncrypted as exc:
                raise PdfEncryptedError() from exc
            except PdfCorrupt as exc:
                raise PdfCorruptError() from exc
            limit = int(settings.MAX_PDF_PAGES)
            if page_count > limit:
                raise PdfTooManyPagesError(
                    f"The PDF has {page_count} pages; the maximum is {limit} pages."
                )
    except BaseException:
        _remove(tmp.path)
        raise
    return ValidatedUpload(
        path=tmp.path, size=tmp.size, sha256=tmp.sha256, ext=ext, mime_type=sniffed, page_count=page_count
    )
