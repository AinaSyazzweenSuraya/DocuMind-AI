"""Property 47 (task 37.6): keyword query escaping never raises and never changes query structure.

Also covers the keyword-search half of Property 39.
"""
from __future__ import annotations

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.ai.retrieve import KeywordIndex, fts_query, keyword_search
from tests.fixtures.db import new_test_db
from tests.integration.test_chunks_fts import _chunk
from tests.integration.test_schema_wide import _insert_document

pytestmark = pytest.mark.property

_META = ['"', "'", "*", "(", ")", ":", "-", "^", "AND", "OR", "NOT", "NEAR", "NEAR/2", ";", "--", "%", "\\", "é", "日本", "x", " "]
_queries = st.one_of(
    st.text(min_size=1, max_size=80),
    st.lists(st.sampled_from(_META + ["alpha", "beta"]), min_size=1, max_size=12).map(" ".join),
).filter(lambda s: s != "")

_TOKEN = re.compile(r"\w+")
_QUOTED = re.compile(r'^"\w+"( OR "\w+")*$')


# Feature: documind-ai, Property 47: Keyword query escaping never raises and never changes query structure
# **Validates: Requirements 10.9, 10.7**
@settings(max_examples=100, deadline=None)
@given(query=_queries)
def test_keyword_query_escaping_never_raises(query):
    match = fts_query(query)
    tokens = _TOKEN.findall(query)
    if not tokens:
        assert match is None
    else:
        assert match is not None and _QUOTED.match(match)
        assert match.count(" OR ") == min(len(tokens), 32) - 1

    db = new_test_db()
    try:
        with db.engine.begin() as c:
            _insert_document(c)
            _chunk(c, "doc-1", 0, "alpha beta gamma OR NOT x")
        with db.engine.connect() as c:
            hits = keyword_search(c, query)
        assert isinstance(hits, list)
        if match is None:
            assert hits == []
        assert isinstance(KeywordIndex(db.engine).search(query), list)
    finally:
        db.engine.dispose()
