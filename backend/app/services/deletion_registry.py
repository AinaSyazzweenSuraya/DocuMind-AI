"""In-process deletion registry (design 3.5 'DELETE while PROCESSING').

The delete service marks a document id with ``deleting``; ``JobRunner.claim`` checks the mark under the
same mutex, so a queued job for a document being deleted is skipped.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator


class DeletionRegistry:
    def __init__(self) -> None:
        self._mutex = threading.RLock()
        self._ids: set[str] = set()

    @contextmanager
    def deleting(self, document_id: str) -> Iterator[None]:
        """Mark ``document_id`` as being deleted for the duration of the block."""
        with self._mutex:
            self._ids.add(document_id)
        try:
            yield
        finally:
            with self._mutex:
                self._ids.discard(document_id)

    def is_deleting(self, document_id: str) -> bool:
        with self._mutex:
            return document_id in self._ids

    @contextmanager
    def guard(self, document_id: str) -> Iterator[bool]:
        """Hold the mutex while the caller works; yields True when the document is not being deleted."""
        with self._mutex:
            yield document_id not in self._ids
