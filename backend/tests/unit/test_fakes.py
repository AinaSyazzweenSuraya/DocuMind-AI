"""Unit tests for the shared fakes (task 12.2)."""
from __future__ import annotations

import json
import struct
import zlib

import pytest

from app.services.ai.agent import WorkflowAgent
from app.services.ai.classify import Classifier
from app.services.ai.embed import Embedder
from app.services.ai.extract import Extractor
from app.services.ai.ocr import OcrEngine
from app.services.ai.rag import RagGenerator
from app.services.ai.retrieve import Retriever, VectorPoint, VectorStore
from app.services.ai.validate import DuplicateKey, DuplicateLookup, Validator
from tests.fixtures import fakes as f


@pytest.mark.parametrize("fake,proto", [
    (f.FakeOcrEngine(), OcrEngine), (f.FakeClassifier(), Classifier), (f.FakeExtractor(), Extractor),
    (f.FakeValidator(), Validator), (f.FakeDuplicateLookup(), DuplicateLookup), (f.FakeEmbedder(), Embedder),
    (f.InMemoryVectorStore(), VectorStore), (f.FakeRetriever(), Retriever),
    (f.FakeRagGenerator(), RagGenerator), (f.FakeWorkflowAgent(), WorkflowAgent),
])
def test_fake_satisfies_protocol(fake, proto):
    assert isinstance(fake, proto)


def test_ocr_scripted_failure_timeout_and_delay(tmp_path):
    eng = f.FakeOcrEngine({1: "hello", 2: f.FakeOcrEngine.failed(2), 3: "timeout", 4: ValueError("boom")},
                          delays={5: 0.01})
    p = tmp_path / "x.png"
    assert eng.extract_text(p, 1, 1.0).text == "hello"
    assert eng.extract_text(p, 2, 1.0).status == "failed"
    with pytest.raises(f.FakeTimeout):
        eng.extract_text(p, 3, 1.0)
    with pytest.raises(ValueError):
        eng.extract_text(p, 4, 1.0)
    assert eng.extract_text(p, 5, 1.0).status == "succeeded"
    assert [c[1] for c in eng.calls] == [1, 2, 3, 4, 5]


def test_ollama_scripts_and_records_calls():
    c = f.FakeOllamaClient([{"a": 1}, RuntimeError("down"), "last"])
    assert json.loads(c.generate_json("p1", 5.0)) == {"a": 1}
    with pytest.raises(RuntimeError):
        c.generate_json("p2", 5.0)
    assert c.generate_json("p3", 5.0) == "last"
    assert c.generate_json("p4", 5.0) == "last"
    assert c.health() is True and f.FakeOllamaClient(healthy=False).health() is False
    assert [x["prompt"] for x in c.calls] == ["p1", "p2", "p3", "p4"]


def test_embedder_deterministic_and_failure():
    e = f.FakeEmbedder(dim=12)
    a, b = e.embed(["x", "x"])
    assert a == b and len(a) == 12 and e.embed(["y"])[0] != a
    with pytest.raises(f.FakeStageError):
        f.FakeEmbedder(fail_with=f.FakeStageError("no")).embed(["x"])


def test_vector_store_upsert_search_delete_and_failure():
    emb = f.FakeEmbedder()
    s = f.InMemoryVectorStore()
    s.upsert([VectorPoint(f"{d}-{i}", emb.embed([f"{d}{i}"])[0], {"document_id": d}) for d in ("d1", "d2") for i in range(2)])
    s.upsert([VectorPoint("d1-0", emb.embed(["d10"])[0], {"document_id": "d1"})])  # idempotent
    assert len(s.points) == 4
    assert s.search(emb.embed(["d10"])[0], 1, 1.0)[0].id == "d1-0"
    s.set_document_type("d2", "invoice")
    assert s.points["d2-0"].payload["document_type"] == "invoice"
    s.delete_document("d1")
    assert set(s.points) == {"d2-0", "d2-1"}
    s.delete_document("missing")
    s.fail_with = f.FakeStageError("down")
    with pytest.raises(f.FakeStageError):
        s.upsert([])


def _filter_store():
    s = f.InMemoryVectorStore()
    s.upsert([
        VectorPoint("a", [1.0, 0.0], {"document_id": "d1"}),
        VectorPoint("b", [0.8, 0.6], {"document_id": "d2"}),
        VectorPoint("c", [0.0, 1.0], {"document_id": "d3"}),
    ])
    return s


def test_vector_store_cosine_ordering_and_top_k():
    s = _filter_store()
    assert [h.id for h in s.search([1.0, 0.0], 3, 1.0)] == ["a", "b", "c"]
    hits = s.search([1.0, 0.0], 2, 1.0)
    assert [h.id for h in hits] == ["a", "b"]
    assert hits[0].score == pytest.approx(1.0) and hits[1].score == pytest.approx(0.8)


def test_vector_store_filters_and_exclusion():
    s = _filter_store()
    s.set_document_type("d2", "invoice")
    assert [h.id for h in s.search([1.0, 0.0], 5, 1.0, document_id="d2")] == ["b"]
    assert [h.id for h in s.search([1.0, 0.0], 5, 1.0, document_type="invoice")] == ["b"]
    assert [h.id for h in s.search([1.0, 0.0], 5, 1.0, exclude_document_ids=["d1"])] == ["b", "c"]


def test_vector_store_new_methods_failure_injection():
    s = _filter_store()
    s.fail_with = f.FakeStageError("down")
    for call in (
        lambda: s.search([1.0, 0.0], 1, 1.0, exclude_document_ids=["d1"]),
        lambda: s.set_document_type("d1", "x"),
        lambda: s.delete_document("d1"),
    ):
        with pytest.raises(f.FakeStageError):
            call()
    assert len(s.points) == 3


def test_duplicate_lookup():
    d = f.FakeDuplicateLookup()
    k = DuplicateKey(("a", "1"))
    assert d.has_earlier_duplicate("x", "invoice", k) is False
    d.add("invoice", k)
    assert d.has_earlier_duplicate("x", "invoice", k) is True
    assert d.has_earlier_duplicate("x", "receipt", k) is False


def test_other_stage_fakes_failure_injection():
    boom = f.FakeStageError("x")
    with pytest.raises(f.FakeStageError):
        f.FakeClassifier(boom).classify("t", 1.0)
    with pytest.raises(f.FakeStageError):
        f.FakeExtractor(boom).extract("t", "invoice", 1.0)
    with pytest.raises(f.FakeStageError):
        f.FakeValidator(boom).validate("d", "invoice", {})
    with pytest.raises(f.FakeStageError):
        f.FakeRetriever(fail_with=boom).search("q", "semantic", 3)
    with pytest.raises(f.FakeStageError):
        f.FakeRagGenerator(fail_with=boom).answer("q", [], 1.0)
    assert f.FakeWorkflowAgent().next_stage(None).next_stage is None  # type: ignore[arg-type]


def test_synthetic_fixtures_are_well_formed():
    png = f.make_png_bytes(4, 3)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    w, h = struct.unpack(">II", png[16:24])
    assert (w, h) == (4, 3)
    idat_len = struct.unpack(">I", png[33:37])[0]
    assert len(zlib.decompress(png[41:41 + idat_len])) == 3 * (1 + 4)
    jpg = f.make_jpeg_bytes()
    assert jpg[:2] == b"\xff\xd8" and jpg[-2:] == b"\xff\xd9"
    pdf = f.make_pdf_bytes(3)
    assert pdf.startswith(b"%PDF-") and b"/Count 3" in pdf
    json.loads(f.VALID_STRICT_JSON)
    with pytest.raises(json.JSONDecodeError):
        json.loads(f.VALID_LENIENT_JSON)
    with pytest.raises(json.JSONDecodeError):
        json.loads(f.INVALID_JSON)
