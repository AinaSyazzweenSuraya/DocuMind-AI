"""Indexer happy path (task 38.1): write order, payload, OCR-only text, re-index idempotence.

Requirements: 9.1, 9.2, 9.3, 9.4, 9.5
"""
from __future__ import annotations

from sqlalchemy import event, text

from app.repositories import document_chunks_repo, documents_repo, ocr_results_repo
from app.services.ai.retrieve import point_id
from app.services.indexing_service import Indexer
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import FakeEmbedder, InMemoryVectorStore

PAGE1 = "Invoice number INV-1. Total due is ten dollars."
PAGE2 = "Second page body text."


def _seed(db, pages=((1, PAGE1), (2, PAGE2)), doc_id="doc-1"):  # noqa: ANN001
    with db.session_factory() as s:
        documents_repo.create(
            s, original_filename="a.pdf", file_path="p/a.pdf", file_hash="h-" + doc_id,
            mime_type="application/pdf", file_size=1, id=doc_id,
        )
        for n, body in pages:
            ocr_results_repo.upsert_page(
                s, document_id=doc_id, page_number=n, ocr_engine="fake", status="completed", extracted_text=body
            )
        s.commit()


def _fts_count(db):  # noqa: ANN001
    with db.engine.connect() as c:
        return c.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()


def test_order_payload_and_index_status_last():
    db = new_test_db()
    _seed(db)
    events: list[str] = []
    seen: dict[str, int] = {}

    event.listen(db.engine, "commit", lambda conn: events.append("commit"))

    class SpyEmbedder(FakeEmbedder):
        def embed(self, texts):  # noqa: ANN001
            events.append("embed")
            with db.engine.connect() as c:
                seen["chunks"] = c.execute(text("SELECT COUNT(*) FROM document_chunks")).scalar()
                seen["fts"] = c.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()
                seen["status"] = c.execute(text("SELECT index_status FROM documents")).scalar()
            return super().embed(texts)

    class SpyStore(InMemoryVectorStore):
        def upsert(self, points):  # noqa: ANN001
            events.append("upsert")
            super().upsert(points)

    store = SpyStore()
    n = Indexer(db.session_factory, SpyEmbedder(), store, max_chars=500).index_document("doc-1")

    assert events.index("commit") < events.index("embed") < events.index("upsert")
    assert seen["chunks"] == seen["fts"] == n == 2
    assert seen["status"] != "indexed"  # status is set last
    with db.session_factory() as s:
        assert documents_repo.get(s, "doc-1").index_status == "indexed"
        chunks = document_chunks_repo.list_by_document(s, "doc-1")
    assert len(store.points) == n
    for c in chunks:
        p = store.points[point_id("doc-1", c.chunk_index)]
        assert p.payload == {
            "document_id": "doc-1", "page_number": c.page_number, "chunk_index": c.chunk_index,
            "document_type": "unclassified", "chunk_text": c.chunk_text,
        }


def test_only_ocr_text_is_used_and_failed_pages_skipped():
    db = new_test_db()
    _seed(db, pages=((1, "alpha text here."),))
    with db.session_factory() as s:
        ocr_results_repo.upsert_page(
            s, document_id="doc-1", page_number=2, ocr_engine="fake", status="failed", extracted_text="ignored words"
        )
        documents_repo.set_classification(s, "doc-1", "invoice", 0.9)
        s.commit()
    embedder, store = FakeEmbedder(), InMemoryVectorStore()
    Indexer(db.session_factory, embedder, store, max_chars=500).index_document("doc-1")
    assert embedder.calls == [["alpha text here."]]
    assert {p.payload["document_type"] for p in store.points.values()} == {"invoice"}


def test_reindex_does_not_duplicate_chunks_fts_or_vectors():
    db = new_test_db()
    _seed(db)
    store = InMemoryVectorStore()
    indexer = Indexer(db.session_factory, FakeEmbedder(), store, max_chars=500)
    indexer.index_document("doc-1")
    ids = set(store.points)
    indexer.index_document("doc-1")
    assert set(store.points) == ids and len(store.points) == 2
    with db.session_factory() as s:
        assert len(document_chunks_repo.list_by_document(s, "doc-1")) == 2
    assert _fts_count(db) == 2
