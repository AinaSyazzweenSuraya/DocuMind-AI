"""Property 23 (task 45.3): RAG citations are 1-based, match claimed usage, deduplicated, at most 5."""
from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.ai.prompts.registry import PromptRegistry
from app.services.ai.rag import REFUSAL_TEXT, OllamaRag, map_citations
from app.services.ai.retrieve import SearchHit
from tests.fixtures.fakes import FakeOllamaClient

pytestmark = pytest.mark.property

_hit = st.builds(
    lambda d, p, i: SearchHit(document_id=d, chunk_id=f"c{i}", text=f"text {i}", score=0.5,
                              page_number=p, original_filename=f"{d}.pdf"),
    st.sampled_from(["d1", "d2", "d3"]),
    st.one_of(st.none(), st.integers(1, 3)),
    st.integers(0, 1000),
)
_hits = st.lists(_hit, max_size=5)
_claims = st.lists(
    st.one_of(st.integers(-3, 9), st.integers(-3, 9), st.booleans(), st.none(), st.text(max_size=3),
              st.floats(allow_nan=False, allow_infinity=False)),
    max_size=12,
)
_PROMPTS = PromptRegistry(num_ctx=8192)


def _expected(claims: list, hits: list[SearchHit]) -> list[SearchHit]:
    out, seen = [], set()
    for n in claims:
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(hits):
            continue
        h = hits[n - 1]
        key = (h.document_id, h.page_number)
        if key not in seen:
            seen.add(key)
            out.append(h)
    return out[:5]


# Feature: documind-ai, Property 23: RAG citations are 1-based, match claimed usage, are deduplicated, and never exceed 5
@settings(max_examples=100, deadline=None)
@given(hits=_hits, claims=_claims)
def test_map_citations_matches_claims(hits: list[SearchHit], claims: list) -> None:
    """**Validates: Requirements 11.3, 11.4**"""
    cites = map_citations(claims, hits, {})
    exp = _expected(claims, hits)
    assert len(cites) <= 5
    assert [(c.document_id, c.page_number) for c in cites] == [(h.document_id, h.page_number) for h in exp]
    assert len({(c.document_id, c.page_number) for c in cites}) == len(cites)
    retrieved = {(h.document_id, h.page_number) for h in hits}
    assert all((c.document_id, c.page_number) in retrieved for c in cites)


# Feature: documind-ai, Property 23: RAG citations are 1-based, match claimed usage, are deduplicated, and never exceed 5
@settings(max_examples=100, deadline=None)
@given(hits=_hits, claims=_claims, refusal=st.booleans(), answer=st.text(min_size=1, max_size=20))
def test_ollama_rag_sources(hits: list[SearchHit], claims: list, refusal: bool, answer: str) -> None:
    """**Validates: Requirements 11.3, 11.4**"""
    text = REFUSAL_TEXT if refusal else answer
    if not refusal and text.strip().casefold() == REFUSAL_TEXT.casefold():
        text = "x"
    reply = json.dumps({"answer": text, "used_chunk_indices": claims})
    rag = OllamaRag(FakeOllamaClient([reply]), _PROMPTS)
    result = rag.answer("q?", hits, 5.0)
    exp = [] if refusal or not hits else _expected(
        [c for c in claims if isinstance(c, int) and not isinstance(c, bool)], hits)
    assert result.sources == exp
    assert len(result.sources) <= 5
    if not exp:
        assert result.answer == REFUSAL_TEXT and result.sources == []
    else:
        assert result.answer == text.strip()
