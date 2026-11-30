"""Unit tests for the chunker (task 37.1; Req 9.1, 9.2)."""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import get_settings
from app.services.chunking import chunk_pages


@pytest.fixture
def settings_env(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_LOCAL_PATH", str(tmp_path / "qdrant"))
    for k, v in {
        "DATABASE_URL": "sqlite:///x.db",
        "OLLAMA_BASE_URL": "http://localhost:11434",
        "OLLAMA_MODEL": "m",
        "EMBEDDING_MODEL": "e",
        "CORS_ALLOWED_ORIGINS": "http://localhost:3000",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CHUNK_MAX_CHARS", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_default_limit_is_500(settings_env):
    chunks = chunk_pages([(1, "word " * 400)])
    assert len(chunks) > 1
    assert all(1 <= len(c["chunk_text"]) <= 500 for c in chunks)


def test_blank_line_and_sentence_boundaries():
    text = "First one. Second one.\n\nThird para here."
    out = chunk_pages([(1, text)], max_chars=500)
    assert [c["chunk_text"] for c in out] == ["First one. Second one.", "Third para here."]
    out = chunk_pages([(1, text)], max_chars=12)
    assert [c["chunk_text"] for c in out] == ["First one.", "Second one.", "Third para", "here."]


def test_long_sentence_hard_cut_prefers_whitespace():
    out = chunk_pages([(1, "alpha beta gamma delta")], max_chars=11)
    assert [c["chunk_text"] for c in out] == ["alpha beta", "gamma delta"]
    out = chunk_pages([(1, "x" * 25)], max_chars=10)
    assert [c["chunk_text"] for c in out] == ["x" * 10, "x" * 10, "x" * 5]


def test_empty_and_whitespace_pages_produce_nothing():
    assert chunk_pages([(1, ""), (2, "  \n\n \t")], max_chars=500) == []


def test_multi_page_indices_and_no_page_crossing():
    out = chunk_pages([(1, "Hello."), (2, "  "), (3, "World."), (4, "Again.")], max_chars=500)
    assert [(c["page_number"], c["chunk_index"], c["chunk_text"]) for c in out] == [
        (1, 0, "Hello."),
        (3, 1, "World."),
        (4, 2, "Again."),
    ]


@settings(max_examples=100, deadline=None)
@given(st.lists(st.text(max_size=300), max_size=4), st.integers(min_value=1, max_value=40))
def test_property_bounds_indices_deterministic(texts, limit):
    pages = list(enumerate(texts, start=1))
    out = chunk_pages(pages, max_chars=limit)
    assert out == chunk_pages(pages, max_chars=limit)
    assert [c["chunk_index"] for c in out] == list(range(len(out)))
    assert all(1 <= len(c["chunk_text"]) <= limit for c in out)
    pn = [c["page_number"] for c in out]
    assert pn == sorted(pn)
