"""Task 36.1: SentenceTransformerEmbedder (fake model) and one live test with the real cached model."""
from __future__ import annotations

import logging
import math
import subprocess
import sys

import pytest

from app.services.ai.embed import Embedder, EmbeddingError, SentenceTransformerEmbedder


class _Tok:
    def encode(self, text, add_special_tokens=True):
        return text.split()


class FakeModel:
    max_seq_length = 4

    def __init__(self, dim=3, fail=False):
        self._dim = dim
        self.fail = fail
        self.tokenizer = _Tok()
        self.calls = []

    def get_embedding_dimension(self):
        return self._dim

    def encode(self, texts, **kwargs):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append((list(texts), kwargs))
        return [[float(len(t)), 0.0, 1.0][: self._dim] for t in texts]


def _make(model):
    return SentenceTransformerEmbedder("fake", model_loader=lambda name: model)


def test_dim_and_protocol():
    emb = _make(FakeModel(dim=3))
    assert isinstance(emb, Embedder)
    assert emb.dim == 3


def test_batch_order_and_normalize_flag():
    model = FakeModel()
    out = _make(model).embed(["a", "bbb", "cc"])
    assert [v[0] for v in out] == [1.0, 3.0, 2.0]
    assert model.calls[0][1]["normalize_embeddings"] is True
    assert _make(model).embed([]) == []


def test_truncation_warning(caplog):
    emb = _make(FakeModel())
    with caplog.at_level(logging.WARNING, logger="app.services.ai.embed"):
        emb.embed(["one two", "one two three four five"])
    assert len(caplog.records) == 1
    assert "chunk 1" in caplog.records[0].getMessage()


def test_load_failure_mapped():
    def loader(name):
        raise OSError("not cached")

    with pytest.raises(EmbeddingError, match="embedding: cannot load model"):
        SentenceTransformerEmbedder("x", model_loader=loader).embed(["a"])


def test_encode_failure_mapped():
    with pytest.raises(EmbeddingError, match="embedding: encode failed"):
        _make(FakeModel(fail=True)).embed(["a"])


def test_import_app_main_does_not_import_torch_or_paddle():
    code = (
        "import sys, app.main, app.services.ai.embed, app.bootstrap.embedder;"
        "bad=[m for m in ('torch','sentence_transformers','paddle','paddleocr') if m in sys.modules];"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.live
def test_live_real_model_embeds_normalized_384():
    emb = SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2")
    vectors = emb.embed(["Invoice total RM 100.00", "Delivery order for paper"])
    assert emb.dim == 384
    assert len(vectors) == 2 and all(len(v) == 384 for v in vectors)
    for v in vectors:
        assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, abs_tol=1e-3)
