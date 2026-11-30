"""OllamaRag unit tests (tasks 45.1, 45.2) with FakeOllamaClient."""
from __future__ import annotations

import pytest

from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from app.services.ai.rag import REFUSAL_TEXT, OllamaRag, RagGenerator, map_citations
from app.services.ai.retrieve import SearchHit
from tests.fixtures.fakes import FakeOllamaClient


def _hits() -> list[SearchHit]:
    return [
        SearchHit("d1", "c1", "Total due is 10.00 USD", 0.9, page_number=2, original_filename="inv.pdf"),
        SearchHit("d2", "c2", "Payment within 30 days", 0.8, page_number=1, original_filename="contract.pdf"),
    ]


def _rag(*responses) -> tuple[OllamaRag, FakeOllamaClient]:
    client = FakeOllamaClient(list(responses))
    return OllamaRag(client, PromptRegistry(num_ctx=8192)), client


def test_satisfies_protocol() -> None:
    assert isinstance(_rag()[0], RagGenerator)


def test_prompt_numbers_context_from_one_and_passes_timeout() -> None:
    rag, client = _rag({"answer": "10.00 USD", "used_chunk_indices": [1]})
    rag.generate("What is due?", _hits(), 60)
    prompt = client.calls[0]["prompt"]
    assert "[1] (doc: inv.pdf, page 2) Total due is 10.00 USD" in prompt
    assert "[2] (doc: contract.pdf, page 1) Payment within 30 days" in prompt
    assert "[0]" not in prompt and "[3]" not in prompt
    assert "What is due?" in prompt
    assert client.calls[0]["timeout_s"] == 60


def test_parses_answer_and_used_indices() -> None:
    rag, _ = _rag({"answer": " 10.00 USD ", "used_chunk_indices": [2, 1, 0, -1, 9]})
    result = rag.generate("q", _hits(), 60)
    assert result.answer == "10.00 USD"
    assert result.used_chunk_indices == [2, 1, 0, -1, 9]  # raw claims; validation is map_citations


def test_accepts_used_context_key_and_ignores_non_integers() -> None:
    rag, _ = _rag({"answer": "a", "used_context": [1, "2", True, 1.5, None]})
    assert rag.generate("q", _hits(), 60).used_chunk_indices == [1]


def test_missing_or_bad_used_list_gives_empty() -> None:
    rag, _ = _rag({"answer": "a", "used_chunk_indices": "1"})
    assert rag.generate("q", _hits(), 60).used_chunk_indices == []


def test_malformed_json_is_repaired_once() -> None:
    rag, client = _rag("not json", {"answer": "ok", "used_chunk_indices": [1]})
    assert rag.generate("q", _hits(), 60).answer == "ok"
    assert len(client.calls) == 2 and "not a valid JSON" in client.calls[1]["prompt"]


@pytest.mark.parametrize("bad", ["not json", "[1]", '{"used_chunk_indices": [1]}', '{"answer": 5}'])
def test_unparsable_after_repair_raises_llm_unavailable(bad: str) -> None:
    rag, client = _rag(bad)
    with pytest.raises(LlmUnavailable):
        rag.generate("q", _hits(), 60)
    assert len(client.calls) == 2


def test_timeout_maps_to_llm_unavailable() -> None:
    rag, _ = _rag(LlmUnavailable("The language model timed out."))
    with pytest.raises(LlmUnavailable):
        rag.answer("q", _hits(), 60)


def test_no_context_refuses_without_calling_model() -> None:
    rag, client = _rag()
    result = rag.generate("q", [], 60)
    assert result.answer == REFUSAL_TEXT and result.used_chunk_indices == []
    assert client.calls == []


def test_answer_fills_sources_from_cited_hits() -> None:
    rag, _ = _rag({"answer": "10.00 USD", "used_chunk_indices": [2, 1]})
    out = rag.answer("q", _hits(), 60)
    assert out.answer == "10.00 USD" and [h.document_id for h in out.sources] == ["d2", "d1"]


@pytest.mark.parametrize("reply", [
    {"answer": "  THE documents do not contain the answer. ", "used_chunk_indices": [1]},
    {"answer": "something", "used_chunk_indices": [0, -1, 3]},
    {"answer": "something", "used_chunk_indices": []},
])
def test_refusal_or_no_valid_citation_gives_refusal_and_no_sources(reply) -> None:
    out = _rag(reply)[0].answer("q", _hits(), 60)
    assert out.answer == REFUSAL_TEXT and out.sources == []


def test_no_chunks_refuses_with_no_sources() -> None:
    out = _rag()[0].answer("q", [], 60)
    assert out.answer == REFUSAL_TEXT and out.sources == []


def test_map_citations_rules() -> None:
    hits = _hits() + [SearchHit("d1", "c3", "more", 0.5, page_number=2)] + [
        SearchHit(f"x{i}", f"cx{i}", "t", 0.1, page_number=1) for i in range(6)
    ]
    names = {h.document_id: f"{h.document_id}.pdf" for h in hits}
    assert map_citations([0, -1, 99], hits, names) == []
    assert map_citations([True, 1.5], hits, names) == []  # type: ignore[list-item]
    out = map_citations([2, 1, 3, 2], hits, names)  # 3 is the same (doc, page) as 1
    assert [(c.document_id, c.page_number, c.original_filename) for c in out] == [
        ("d2", 1, "d2.pdf"), ("d1", 2, "d1.pdf")]
    assert len(map_citations(list(range(1, len(hits) + 1)), hits, names)) == 5