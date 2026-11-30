"""Embedding stage: the Embedder Protocol and the SentenceTransformer implementation (design 3.4, task 36.1).

``torch`` / ``sentence_transformers`` are imported lazily, on the first model use, never at module import.
D-TORCH-FIRST: on Windows torch must be imported before paddle. ``_import_sentence_transformers`` imports
torch first. The backend process never imports paddle when ``OCR_ISOLATE_PROCESS`` is true (the persistent
OCR worker process owns paddle); in-process OCR mode imports torch first in ``app.bootstrap.ocr``.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

EMBEDDING_COMPONENT = "embedding"


class EmbeddingError(Exception):
    """The embedding component failed (model missing or encode error). The indexer catches this."""

    component = EMBEDDING_COMPONENT

    def __init__(self, message: str) -> None:
        super().__init__(f"{EMBEDDING_COMPONENT}: {message}")


@runtime_checkable
class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...

    @property
    def dim(self) -> int: ...


def _import_sentence_transformers() -> Any:
    import torch  # noqa: F401  (must precede paddle on Windows, D-TORCH-FIRST)
    import sentence_transformers

    return sentence_transformers


class SentenceTransformerEmbedder:
    """Local embedder. The model loads on first use; HF offline flags come from ``apply_offline_env``."""

    def __init__(
        self,
        model_name: str,
        model_loader: Callable[[str], Any] | None = None,
        batch_size: int = 32,
    ) -> None:
        self.model_name = model_name
        self._loader = model_loader
        self._batch_size = batch_size
        self._model: Any | None = None
        self._lock = threading.Lock()

    def _get_model(self) -> Any:
        with self._lock:
            if self._model is None:
                try:
                    loader = self._loader
                    if loader is None:
                        loader = _import_sentence_transformers().SentenceTransformer
                    self._model = loader(self.model_name)
                except Exception as exc:
                    raise EmbeddingError(f"cannot load model {self.model_name!r}: {exc}") from exc
            return self._model

    @property
    def dim(self) -> int:
        model = self._get_model()
        try:
            getter = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
            return int(getter())
        except Exception as exc:
            raise EmbeddingError(f"cannot read embedding dimension: {exc}") from exc

    def _warn_truncation(self, model: Any, texts: list[str]) -> None:
        limit = getattr(model, "max_seq_length", None)
        tokenizer = getattr(model, "tokenizer", None)
        if not limit or tokenizer is None:
            return
        try:
            for index, text in enumerate(texts):
                count = len(tokenizer.encode(text, add_special_tokens=True))
                if count > limit:
                    logger.warning(
                        "chunk %d has %d tokens, above the model max_seq_length %d; the tail is not embedded",
                        index, count, limit,
                    )
        except Exception:  # the check is advisory only
            logger.debug("truncation check failed", exc_info=True)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one normalized vector per text, in input order."""
        if not texts:
            return []
        model = self._get_model()
        self._warn_truncation(model, texts)
        try:
            vectors = model.encode(
                texts, batch_size=self._batch_size, normalize_embeddings=True, show_progress_bar=False
            )
            return [[float(x) for x in row] for row in vectors]
        except Exception as exc:
            raise EmbeddingError(f"encode failed: {exc}") from exc
