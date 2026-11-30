"""FTS5 keyword retriever and query escaping (task 37.5). Requirements: 10.1, 10.9, 10.11, 22.7"""
from __future__ import annotations

from sqlalchemy import text

from app.services.ai.retrieve import KeywordIndex, fts_query, keyword_search
from tests.fixtures.db import new_test_db
from tests.integration.test_chunks_fts import _chunk
from tests.integration.test_schema_wide import _insert_document

NASTY = [
    'say "hello"', "foo*", "(a OR b)", "title:abc", "well-known", "^start", "AND", "OR", "NOT", "NEAR",
    "a NEAR/2 b", "zürich 日本語", '"', "'", "--", "***", "NOT x AND (", "",
]


def test_fts_query_quotes_tokens_and_limits():
    assert fts_query("foo AND bar-baz") == '"foo" OR "AND" OR "bar" OR "baz"'
    assert fts_query("!!! ()") is None
    assert fts_query(" ".join(f"w{i}" for i in range(50))).count(" OR ") == 31


def test_special_characters_never_raise():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c)
        _chunk(c, "doc-1", 0, "hello foo title abc zürich")
        for q in NASTY:
            keyword_search(c, q)


def test_ranking_scores_and_fields():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c)
        _chunk(c, "doc-1", 0, "invoice invoice invoice total")
        _chunk(c, "doc-1", 1, "invoice mentioned once among many other unrelated words here")
        _chunk(c, "doc-1", 2, "nothing relevant")
        hits = keyword_search(c, "invoice")
    assert [h.chunk_index for h in hits] == [0, 1]
    assert hits[0].bm25 < hits[1].bm25 < 0
    assert hits[0].score == -hits[0].bm25 > hits[1].score
    assert (hits[0].document_id, hits[0].page_number) == ("doc-1", 1)


def test_works_regardless_of_index_status_and_query_is_bound():
    db = new_test_db()
    with db.engine.begin() as c:
        _insert_document(c)
        c.execute(text("UPDATE documents SET index_status = 'failed'"))
        _chunk(c, "doc-1", 0, "payload text")
    idx = KeywordIndex(db.engine)
    assert len(idx.search("payload")) == 1
    assert len(idx.search("payload'; DROP TABLE document_chunks; --")) == 1
    with db.engine.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM document_chunks")).scalar() == 1
    assert idx.search("!!!") == []
