"""VectorStore contract: the same assertions run against InMemoryVectorStore and embedded QdrantVectorStore."""

from __future__ import annotations

import pytest

from app.services.ai.retrieve import QdrantVectorStore, VectorPoint, VectorStoreError, point_id
from tests.fixtures.fakes import InMemoryVectorStore

DIM = 4
TIMEOUT = 5.0


class _Harness:
    def __init__(self, store, break_store):
        self.store = store
        self.break_store = break_store


@pytest.fixture(params=["in_memory", "qdrant_local"])
def harness(request, tmp_path):
    if request.param == "in_memory":
        store = InMemoryVectorStore()
        yield _Harness(store, lambda: setattr(store, "fail_with", VectorStoreError()))
        return
    from qdrant_client import QdrantClient

    client = QdrantClient(path=str(tmp_path / "qdrant"))
    store = QdrantVectorStore(client, "contract_chunks", DIM)
    yield _Harness(store, client.close)
    store.close()


def _pt(doc: str, idx: int, vec: list[float], doc_type: str = "invoice") -> VectorPoint:
    return VectorPoint(
        point_id(doc, idx),
        vec,
        {"document_id": doc, "page_number": 1, "chunk_index": idx, "document_type": doc_type, "chunk_text": f"{doc}-{idx}"},
    )


def _seed(store) -> None:
    store.upsert(
        [
            _pt("a", 0, [1.0, 0.0, 0.0, 0.0], "invoice"),
            _pt("a", 1, [0.8, 0.6, 0.0, 0.0], "invoice"),
            _pt("b", 0, [0.0, 1.0, 0.0, 0.0], "contract"),
            _pt("c", 0, [0.6, 0.8, 0.0, 0.0], "contract"),
        ]
    )


def _texts(hits) -> list[str]:
    return [h.payload["chunk_text"] for h in hits]


def test_upsert_is_idempotent(harness):
    s = harness.store
    _seed(s)
    _seed(s)
    hits = s.search([1.0, 0.0, 0.0, 0.0], 10, TIMEOUT)
    assert len(hits) == 4
    s.upsert([_pt("a", 0, [0.0, 0.0, 1.0, 0.0])])
    hits = s.search([0.0, 0.0, 1.0, 0.0], 10, TIMEOUT)
    assert len(hits) == 4
    assert _texts(hits)[0] == "a-0"


def test_cosine_ordering_and_scores(harness):
    s = harness.store
    _seed(s)
    hits = s.search([1.0, 0.0, 0.0, 0.0], 10, TIMEOUT)
    assert _texts(hits) == ["a-0", "a-1", "c-0", "b-0"]
    assert [round(h.score, 4) for h in hits] == [1.0, 0.8, 0.6, 0.0]
    assert all(hits[i].score >= hits[i + 1].score for i in range(len(hits) - 1))


def test_top_k_limits_results(harness):
    s = harness.store
    _seed(s)
    assert _texts(s.search([1.0, 0.0, 0.0, 0.0], 2, TIMEOUT)) == ["a-0", "a-1"]
    assert s.search([1.0, 0.0, 0.0, 0.0], 100, TIMEOUT).__len__() == 4


def test_filters(harness):
    s = harness.store
    _seed(s)
    q = [1.0, 0.0, 0.0, 0.0]
    assert _texts(s.search(q, 10, TIMEOUT, document_id="a")) == ["a-0", "a-1"]
    assert _texts(s.search(q, 10, TIMEOUT, document_type="contract")) == ["c-0", "b-0"]
    assert _texts(s.search(q, 10, TIMEOUT, exclude_document_ids=["a"])) == ["c-0", "b-0"]
    assert _texts(s.search(q, 10, TIMEOUT, exclude_document_ids={"a", "c"})) == ["b-0"]
    assert _texts(s.search(q, 10, TIMEOUT, document_type="contract", exclude_document_ids=["b"])) == ["c-0"]
    assert s.search(q, 10, TIMEOUT, document_id="missing") == []


def test_delete_document(harness):
    s = harness.store
    _seed(s)
    s.delete_document("a")
    assert _texts(s.search([1.0, 0.0, 0.0, 0.0], 10, TIMEOUT)) == ["c-0", "b-0"]
    s.delete_document("a")  # deleting again is a no-op
    s.delete_document("never-existed")
    assert len(s.search([1.0, 0.0, 0.0, 0.0], 10, TIMEOUT)) == 2


def test_set_document_type(harness):
    s = harness.store
    _seed(s)
    s.set_document_type("a", "receipt")
    q = [1.0, 0.0, 0.0, 0.0]
    assert _texts(s.search(q, 10, TIMEOUT, document_type="receipt")) == ["a-0", "a-1"]
    assert _texts(s.search(q, 10, TIMEOUT, document_type="invoice")) == []
    assert all(h.payload["document_type"] == "receipt" for h in s.search(q, 10, TIMEOUT, document_id="a"))
    assert _texts(s.search(q, 10, TIMEOUT, document_type="contract")) == ["c-0", "b-0"]


def test_failures_map_to_vector_store_error(harness):
    s = harness.store
    _seed(s)
    harness.break_store()
    with pytest.raises(VectorStoreError):
        s.search([1.0, 0.0, 0.0, 0.0], 5, TIMEOUT)
    with pytest.raises(VectorStoreError):
        s.upsert([_pt("z", 0, [1.0, 0.0, 0.0, 0.0])])
    with pytest.raises(VectorStoreError):
        s.delete_document("a")
    with pytest.raises(VectorStoreError):
        s.set_document_type("a", "x")
