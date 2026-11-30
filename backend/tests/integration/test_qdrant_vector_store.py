"""QdrantVectorStore against a real embedded QdrantClient (task 36.2, D-26). No network, no service."""
from __future__ import annotations

import pytest
import qdrant_client

from app.core.errors import SearchUnavailableError
from app.services.ai.retrieve import QdrantVectorStore, VectorPoint, VectorStoreError, point_id


@pytest.fixture()
def store(tmp_path):
    client = qdrant_client.QdrantClient(path=str(tmp_path / "q"))
    s = QdrantVectorStore(client, "documind_chunks", 2)
    yield s
    s.close()


def _pt(doc: str, idx: int, vec: list[float], dtype: str = "invoice") -> VectorPoint:
    return VectorPoint(
        point_id(doc, idx),
        vec,
        {"document_id": doc, "page_number": 1, "chunk_index": idx, "document_type": dtype, "chunk_text": f"{doc}-{idx}"},
    )


def _seed(store):
    store.upsert([
        _pt("d1", 0, [1.0, 0.0]),
        _pt("d1", 1, [0.8, 0.6]),
        _pt("d2", 0, [0.0, 1.0], "receipt"),
        _pt("d3", 0, [0.6, 0.8]),
    ])


def test_point_id_is_deterministic_uuid():
    assert point_id("d", 3) == point_id("d", 3) != point_id("d", 4)


def test_upsert_is_idempotent_and_payload_shape(store):
    _seed(store)
    _seed(store)
    hits = store.search([1.0, 0.0], 10, 5)
    assert len(hits) == 4
    top = hits[0]
    assert top.id == point_id("d1", 0)
    assert set(top.payload) == {"document_id", "page_number", "chunk_index", "document_type", "chunk_text"}
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_filtered_search(store):
    _seed(store)
    assert {h.payload["document_id"] for h in store.search([1.0, 0.0], 10, 5, document_id="d1")} == {"d1"}
    assert {h.payload["document_id"] for h in store.search([1.0, 0.0], 10, 5, document_type="receipt")} == {"d2"}
    got = {h.payload["document_id"] for h in store.search([1.0, 0.0], 10, 5, exclude_document_ids={"d1", "d2"})}
    assert got == {"d3"}
    assert len(store.search([1.0, 0.0], 2, 5)) == 2


def test_delete_document_and_set_document_type(store):
    _seed(store)
    store.set_document_type("d1", "contract")
    types = {h.id: h.payload["document_type"] for h in store.search([1.0, 0.0], 10, 5, document_id="d1")}
    assert set(types.values()) == {"contract"} and len(types) == 2
    store.delete_document("d1")
    assert {h.payload["document_id"] for h in store.search([1.0, 0.0], 10, 5)} == {"d2", "d3"}


def test_health_and_error_mapping(tmp_path):
    client = qdrant_client.QdrantClient(path=str(tmp_path / "q"))
    s = QdrantVectorStore(client, "documind_chunks", 2)
    assert s.health() is True
    s.close()
    assert s.health() is False
    with pytest.raises(VectorStoreError) as exc:
        s.search([1.0, 0.0], 1, 5)
    assert isinstance(exc.value, SearchUnavailableError) and exc.value.code == "SEARCH_UNAVAILABLE"
