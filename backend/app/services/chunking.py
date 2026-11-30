"""OCR text chunker (Req 9.1, 9.2; design 10.2).

Per page: split on blank lines, then on sentence ends; sentences are packed greedily into chunks of at
most ``CHUNK_MAX_CHARS`` characters (never joined across paragraphs or pages). Only a sentence longer
than the limit is hard-cut, preferably at whitespace. No overlap. Pure and deterministic.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TypedDict

from app.config import get_settings

_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u3002\uff01\uff1f])\s+")


class ChunkDict(TypedDict):
    page_number: int
    chunk_text: str
    chunk_index: int


def _hard_cut(sentence: str, limit: int) -> list[str]:
    parts: list[str] = []
    rest = sentence
    while len(rest) > limit:
        cut = -1
        for i in range(limit, 0, -1):  # whitespace at index i ends a piece of length i
            if rest[i].isspace():
                cut = i
                break
        if cut < 1 or not rest[:cut].strip():
            cut = limit
        piece = rest[:cut].strip()
        if piece:
            parts.append(piece)
        rest = rest[cut:].lstrip()
    if rest.strip():
        parts.append(rest.strip())
    return parts


def chunk_page(text: str, max_chars: int) -> list[str]:
    """Chunk one page's text into strings of 1..max_chars characters."""
    out: list[str] = []
    for paragraph in _PARAGRAPH_SPLIT.split(text or ""):
        current = ""
        for sentence in _SENTENCE_SPLIT.split(paragraph):
            sentence = sentence.strip()
            if not sentence:
                continue
            pieces = [sentence] if len(sentence) <= max_chars else _hard_cut(sentence, max_chars)
            for piece in pieces:
                if current and len(current) + 1 + len(piece) <= max_chars:
                    current = f"{current} {piece}"
                else:
                    if current:
                        out.append(current)
                    current = piece
        if current:
            out.append(current)
    return out


def chunk_pages(pages: Iterable[tuple[int, str]], max_chars: int | None = None) -> list[ChunkDict]:
    """Chunk ``(page_number, ocr_text)`` pairs in the given (reading) order.

    ``chunk_index`` is document-wide, starts at 0 and increases by 1. Empty or whitespace-only pages
    yield no chunks. ``max_chars`` defaults to the ``CHUNK_MAX_CHARS`` setting.
    """
    limit = max_chars if max_chars is not None else int(get_settings().CHUNK_MAX_CHARS)
    if limit < 1:
        raise ValueError("max_chars must be >= 1")
    chunks: list[ChunkDict] = []
    for page_number, text in pages:
        for piece in chunk_page(text, limit):
            chunks.append({"page_number": page_number, "chunk_text": piece, "chunk_index": len(chunks)})
    return chunks
