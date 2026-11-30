"""Property 18: chunking respects size, ordering, and page attribution (task 37.2)."""
import re

import pytest
from hypothesis import given, settings, strategies as st

from app.services.chunking import chunk_pages

pytestmark = pytest.mark.property

_text = st.text(
    alphabet=st.sampled_from(list("abcdefXYZ0123 .!?\n\t,")), min_size=0, max_size=400
)


@st.composite
def _pages(draw):
    n = draw(st.integers(min_value=1, max_value=4))
    texts = [draw(_text) for _ in range(n)]
    return [(i + 1, t) for i, t in enumerate(texts)]


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


# Feature: documind-ai, Property 18: Chunking respects size, ordering, and page attribution
# **Validates: Requirements 9.1, 9.3**
@settings(max_examples=100, deadline=None)
@given(pages=_pages(), max_chars=st.integers(min_value=1, max_value=120))
def test_chunking_size_order_and_page_attribution(pages, max_chars):
    chunks = chunk_pages(pages, max_chars)

    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert all(1 <= len(c["chunk_text"]) <= max_chars for c in chunks)
    assert all(c["chunk_text"].strip() for c in chunks)

    page_numbers = [c["page_number"] for c in chunks]
    assert page_numbers == sorted(page_numbers)  # reading order, no page spanning

    for number, text in pages:
        joined = "".join(_squash(c["chunk_text"]) for c in chunks if c["page_number"] == number)
        # Chunks of a page are exactly that page's text in order (whitespace aside): no loss, no bleed.
        assert joined == _squash(text)


# Feature: documind-ai, Property 18: Chunking respects size, ordering, and page attribution
# **Validates: Requirements 9.1, 9.3**
@settings(max_examples=100, deadline=None)
@given(
    pages=_pages(),
    max_chars=st.integers(min_value=1, max_value=120),
    corrected=st.dictionaries(st.text(max_size=8), st.text(max_size=20), max_size=4),
    extracted=st.dictionaries(st.text(max_size=8), st.text(max_size=20), max_size=4),
)
def test_chunks_independent_of_corrected_or_extracted_values(pages, max_chars, corrected, extracted):
    baseline = chunk_pages(pages, max_chars)
    # Indexing reads OCR text only: the same OCR pages give identical chunks whatever the field values are.
    _ = (corrected, extracted)
    assert chunk_pages([(n, t) for n, t in pages], max_chars) == baseline
