"""GET /api/documents/{id}/chunks (task 39.6)."""
from tests.api.test_ocr_and_job_endpoints import ctx, _uploaded  # noqa: F401  (ctx is a fixture)
from app.repositories import document_chunks_repo
from tests.fixtures.fakes import FakeOcrEngine


def test_chunks_ordered_by_chunk_index(ctx):
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    doc_id = _uploaded(c, factory)
    with factory() as s:
        document_chunks_repo.replace_chunks(s, doc_id, [  # replaces the chunks the pipeline indexed
            {"page_number": 1, "chunk_text": "c2", "chunk_index": 2},
            {"page_number": 1, "chunk_text": "c0", "chunk_index": 0},
            {"page_number": 2, "chunk_text": "c1", "chunk_index": 1},
        ])
        s.commit()
    r = c.get(f"/api/documents/{doc_id}/chunks")
    assert r.status_code == 200
    body = r.json()
    assert [x["chunk_index"] for x in body] == [0, 1, 2]
    assert [x["chunk_text"] for x in body] == ["c0", "c1", "c2"]
    assert body[1]["page_number"] == 2 and body[0]["document_id"] == doc_id and "id" in body[0]


def test_chunks_empty_and_unknown(ctx):
    c, factory = ctx(FakeOcrEngine(default_text=""))  # empty OCR text: indexing writes no chunks
    doc_id = _uploaded(c, factory)
    assert c.get(f"/api/documents/{doc_id}/chunks").json() == []
    assert c.get("/api/documents/nope/chunks").status_code == 404
