"""Property 37: swapping one pipeline stage for a fake leaves the other seven unaffected (task 51.1).

The eight stages are OCR, classification, extraction, validation, embeddings, retrieval, RAG and the agent.
Five of them (OCR, classification, extraction, validation, embeddings) and the agent run through
``agent_runner.run_agent``; retrieval and RAG run through ``rag_service.ask``. Every test builds a baseline
run, swaps exactly one stage for a different implementation of the same Protocol and compares everything
the other seven stages produced or were called with.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.models.document import Document
from app.repositories import (
    document_chunks_repo, extraction_records_repo, jobs_repo, ocr_results_repo, validation_results_repo,
)
from app.services import job_service, rag_service
from app.services.agent_runner import make_agent_executor
from app.services.ai.agent import SimpleAgent, StageDecision, WorkflowAgent
from app.services.ai.classify import Classifier, ClassificationResult
from app.services.ai.embed import Embedder
from app.services.ai.extract import ExtractionOutcome, Extractor
from app.services.ai.ocr import OcrEngine, OcrPageResult
from app.services.ai.prompts.registry import PromptRegistry
from app.services.ai.rag import OllamaRag, RagAnswer, RagGenerator
from app.services.ai.retrieve import HybridRetriever, KeywordIndex, Retriever, VectorPoint, point_id
from app.services.ai.validate import (
    DuplicateLookup, RuleBasedValidator, ValidationRuleResult, Validator, build_duplicate_key,
)
from app.services.indexing_service import Indexer
from app.services.job_runner import JobRunner
from app.services.stages.base import StageDeps
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import (
    FakeClassifier, FakeDuplicateLookup, FakeEmbedder, FakeExtractor, FakeOcrEngine, FakeOllamaClient,
    FakeRagGenerator, FakeRetriever, FakeValidator, FakeWorkflowAgent, InMemoryVectorStore, make_pdf_bytes,
)
from tests.integration.test_pipeline import _settings, _upload

pytestmark = pytest.mark.property

TEXT = "ACME Ltd invoice INV-1 total 10.00"
DATA = {
    "vendor_name": "ACME Ltd", "invoice_number": "INV-1", "invoice_date": "2024-01-15", "total_amount": "10.00",
}
PIPELINE_STAGES = ["ocr", "classifier", "extractor", "validator", "embedder", "agent"]
RUN_ORDER = ["preprocessing", "ocr", "indexing", "classification", "extraction", "validation"]
PASS_ALL = [ValidationRuleResult(n, True) for n in
            ("required_fields", "date_validity", "numeric_validity", "duplicate", "total_consistency")]


# ----------------------------------------------- alternative implementations of each Protocol (the "fakes")
class AltOcr:
    """Different class from ``FakeOcrEngine``, same output."""

    def __init__(self) -> None:
        self.pages: list[int] = []

    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult:
        self.pages.append(page_number)
        return OcrPageResult(page_number, "succeeded", TEXT, 0.95)


class AltClassifier:
    def __init__(self) -> None:
        self.calls: list[tuple[str, float]] = []

    def classify(self, text: str, timeout_s: float) -> ClassificationResult:
        self.calls.append((text, timeout_s))
        return ClassificationResult("invoice", 0.95)


class AltExtractor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float]] = []

    def extract(self, text: str, document_type: str, timeout_s: float) -> ExtractionOutcome:
        self.calls.append((text, document_type, timeout_s))
        return ExtractionOutcome(json.dumps(DATA), dict(DATA), "succeeded")


class AltEmbedder:
    """Wraps hash vectors of the baseline dimension, so its output equals the baseline's."""

    def __init__(self, dim: int = 8) -> None:
        self._inner = FakeEmbedder(dim)
        self.calls: list[list[str]] = []

    @property
    def dim(self) -> int:
        return self._inner.dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return self._inner.embed(texts)


class AltRag:
    def __init__(self, answer: str = "synthetic answer") -> None:
        self.answer_text = answer
        self.calls: list[tuple[str, list, float]] = []

    def answer(self, question: str, context: list, timeout_s: float) -> RagAnswer:
        self.calls.append((question, list(context), timeout_s))
        return RagAnswer(self.answer_text, list(context))


class SpyRetriever:
    """Delegates to a real retriever and records calls."""

    def __init__(self, inner: Retriever) -> None:
        self.inner = inner
        self.calls: list[tuple[str, str, int]] = []
        self.hits: list = []

    def search(self, query: str, mode: str, top_k: int):
        self.calls.append((query, mode, top_k))
        self.hits = self.inner.search(query, mode, top_k)
        return self.hits


# --------------------------------------------------------------------------------------- pipeline harness
def _baseline_stages() -> dict:
    return {
        "ocr": FakeOcrEngine(default_text=TEXT), "classifier": FakeClassifier(ClassificationResult("invoice", 0.95)),
        "extractor": FakeExtractor(ExtractionOutcome(json.dumps(DATA), dict(DATA), "succeeded")),
        "validator": FakeValidator(list(PASS_ALL)), "embedder": FakeEmbedder(),
        "agent": SimpleAgent(0.7),
    }


def _swapped(name: str) -> dict:
    """Baseline stages with exactly one replaced by a different Protocol implementation."""
    stages = _baseline_stages()
    stages[name] = {
        "ocr": AltOcr, "classifier": AltClassifier, "extractor": AltExtractor, "embedder": AltEmbedder,
        "validator": lambda: RuleBasedValidator(FakeDuplicateLookup()),
        "agent": lambda: FakeWorkflowAgent([StageDecision(s) for s in RUN_ORDER]),
    }[name]()
    return stages


def _calls(stages: dict) -> dict:
    """Per-stage call log in a form that does not depend on generated ids or temp paths."""
    ocr, val = stages["ocr"], stages["validator"]
    return {
        "ocr": sorted(ocr.pages if isinstance(ocr, AltOcr) else [c[1] for c in ocr.calls]),
        "classifier": [c[0] for c in stages["classifier"].calls],  # timeouts are the remaining job budget\n        "extractor": [c[:2] for c in stages["extractor"].calls],
        "validator": ([(c[1], c[2]) for c in val.calls] if isinstance(val, FakeValidator) else "n/a"),
        "embedder": list(stages["embedder"].calls),
        "agent": ([(s.completed_stages) for s in stages["agent"].states]
                  if isinstance(stages["agent"], FakeWorkflowAgent) else "n/a"),
    }


def _run_pipeline(stages: dict, tmp: Path) -> dict:
    db = new_test_db()
    store = InMemoryVectorStore()
    try:
        doc_id, job_id = _upload(db, tmp, make_pdf_bytes(2), pages=2)
        settings = _settings(tmp)
        settings.INDEX_TIMEOUT_S = 30
        indexer = Indexer(db.session_factory, stages["embedder"], store, max_chars=500)
        deps = StageDeps(
            ocr_engine=lambda: stages["ocr"], classifier=lambda: stages["classifier"],
            extractor=lambda: stages["extractor"], validator=lambda: stages["validator"], indexer=lambda: indexer,
        )
        runner = JobRunner(db.session_factory, settings,
                           executor=make_agent_executor(settings, deps, stages["agent"], sleep=lambda s: None))
        try:
            runner.enqueue(job_id).result(30)
        finally:
            runner.shutdown(wait=True)
        with db.session_factory() as s:
            d, j = s.get(Document, doc_id), jobs_repo.get(s, job_id)
            rec = extraction_records_repo.latest(s, doc_id)
            return {
                "doc": (d.status, d.document_type, d.review_reason, d.index_status, d.failed_stage, d.last_error),
                "job": (j.status, {k: v["status"] for k, v in j.stage_progress.items()}),
                "ocr_rows": [(r.page_number, r.status, r.extracted_text)
                             for r in ocr_results_repo.list_by_document(s, doc_id)],
                "chunks": [(c.chunk_index, c.page_number, c.chunk_text)
                           for c in document_chunks_repo.list_by_document(s, doc_id)],
                "extraction": (rec.extraction_status, rec.document_type, rec.extracted_json),
                "validation": [(r.validation_rule, r.result)
                               for r in validation_results_repo.list_by_document(s, doc_id)],
                "vectors": sorted((p.payload.get("chunk_index"), p.payload.get("chunk_text"), tuple(p.vector))
                                  for p in store.points.values()),
                "doc_id": doc_id,
            }
    finally:
        db.engine.dispose()


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    stages = _baseline_stages()
    result = _run_pipeline(stages, tmp_path_factory.mktemp("baseline"))
    assert result["doc"][:3] == ("COMPLETED", "invoice", None), result  # a clean baseline, so a swap can differ
    assert result["job"][1].keys() >= {"ocr", "indexing", "classification", "extraction", "validation"}
    return result, _calls(stages)


@pytest.mark.parametrize("swap", PIPELINE_STAGES)
# Feature: documind-ai, Property 37: Swapping one pipeline stage for a fake leaves the other seven unaffected
# **Validates: Requirements 19.2, 19.3**
def test_swapping_one_pipeline_stage_leaves_the_others_unaffected(swap, baseline, tmp_path):
    base_result, base_calls = baseline
    stages = _swapped(swap)
    result = _run_pipeline(stages, tmp_path)
    calls = _calls(stages)
    for key in ("doc", "job", "ocr_rows", "chunks", "extraction", "validation", "vectors"):
        assert result[key] == base_result[key], f"swapping {swap} changed {key}"
    for stage, log in base_calls.items():
        if stage == swap:
            continue  # the swapped stage's own log is the new implementation's
        assert calls[stage] == log, f"swapping {swap} changed the calls of {stage}"


def test_swapped_stage_is_the_one_that_ran(tmp_path):
    for name in PIPELINE_STAGES:
        stages = _swapped(name)
        _run_pipeline(stages, tmp_path / name)
        impl = stages[name]
        if name == "ocr":
            assert impl.pages == [1, 2]
        elif name == "agent":
            assert len(impl.states) == len(RUN_ORDER) + 1
        elif name == "validator":
            assert isinstance(impl, RuleBasedValidator) and isinstance(impl._dups, FakeDuplicateLookup)
            assert len(impl._dups.calls) == 1
        else:
            assert impl.calls, f"{name} fake was never called"


def test_all_swapped_fakes_satisfy_their_protocols():
    assert isinstance(AltOcr(), OcrEngine) and isinstance(AltClassifier(), Classifier)
    assert isinstance(AltExtractor(), Extractor) and isinstance(AltEmbedder(), Embedder)
    assert isinstance(AltRag(), RagGenerator) and isinstance(FakeWorkflowAgent(), WorkflowAgent)
    assert isinstance(RuleBasedValidator(FakeDuplicateLookup()), Validator)
    assert isinstance(FakeDuplicateLookup(), DuplicateLookup)


def test_rule_based_validator_with_fake_duplicate_lookup_output_is_used(tmp_path, baseline):
    """The real rule engine runs on a fake DuplicateLookup; the lookup's answer is the stored `duplicate` row."""
    base_result, base_calls = baseline
    lookup = FakeDuplicateLookup()
    lookup.add("invoice", build_duplicate_key("invoice", DATA))
    stages = _baseline_stages()
    stages["validator"] = RuleBasedValidator(lookup)
    result = _run_pipeline(stages, tmp_path)
    assert ("duplicate", "fail") in result["validation"] and len(lookup.calls) == 1
    assert result["doc"][:3] == ("NEEDS_REVIEW", "invoice", "validation_failed")
    for key in ("ocr_rows", "chunks", "extraction", "vectors"):  # the other stages are untouched
        assert result[key] == base_result[key]
    assert _calls(stages)["classifier"] == base_calls["classifier"]


def test_embedder_output_is_used_and_chunks_are_unchanged(tmp_path, baseline):
    base_result, _ = baseline
    stages = _baseline_stages()
    stages["embedder"] = FakeEmbedder(dim=16)
    result = _run_pipeline(stages, tmp_path)
    assert {len(v[2]) for v in result["vectors"]} == {16} and result["vectors"]
    for key in ("doc", "job", "ocr_rows", "chunks", "extraction", "validation"):
        assert result[key] == base_result[key]


# --------------------------------------------------------------------------- retrieval and RAG (chat flow)
CHUNKS = ["alpha invoice total", "beta receipt coffee", "gamma contract clause"]


def _chat_env():
    db = new_test_db()
    store, embedder = InMemoryVectorStore(), FakeEmbedder()
    with db.session_factory() as s:
        s.add(Document(id="d1", original_filename="a.pdf", file_path="a.pdf", file_hash="h1",
                       mime_type="application/pdf", file_size=1, index_status="indexed"))
        s.flush()
        document_chunks_repo.bulk_insert(
            s, "d1", [{"page_number": i + 1, "chunk_index": i, "chunk_text": t} for i, t in enumerate(CHUNKS)]
        )
        s.commit()
    store.upsert([
        VectorPoint(point_id("d1", i), embedder.embed([t])[0],
                    {"document_id": "d1", "chunk_index": i, "page_number": i + 1, "chunk_text": t})
        for i, t in enumerate(CHUNKS)
    ])
    return db, HybridRetriever(KeywordIndex(db.engine), store, embedder, timeout_s=5)


def _ask(make_retriever, generator):
    """Run one chat turn; ``make_retriever`` receives the real HybridRetriever and returns the stage to use."""
    db, real = _chat_env()
    retriever = make_retriever(real)
    try:
        with db.session_factory() as s:
            res = rag_service.ask(s, retriever, generator, "alpha invoice total", None, 5)
        return retriever, SimpleNamespace(answer=res.answer, citations=list(res.citations))
    finally:
        db.engine.dispose()


def _chat_baseline():
    gen = FakeRagGenerator()
    spy, base = _ask(SpyRetriever, gen)
    return spy, gen, base

# Feature: documind-ai, Property 37: Swapping one pipeline stage for a fake leaves the other seven unaffected
# **Validates: Requirements 19.2, 19.3**
def test_swapping_retriever_leaves_rag_and_the_rest_unaffected():
    spy, gen, base = _chat_baseline()
    assert base.citations and spy.hits
    fake = FakeRetriever(hits=list(spy.hits))
    alt_gen = FakeRagGenerator()
    _, swapped = _ask(lambda real: fake, alt_gen)
    assert fake.calls == spy.calls  # the fake received the same query, mode and top_k
    assert alt_gen.calls == gen.calls  # RAG saw the fake's hits exactly as it saw the real ones
    assert swapped.answer == base.answer and swapped.citations == base.citations


# Feature: documind-ai, Property 37: Swapping one pipeline stage for a fake leaves the other seven unaffected
# **Validates: Requirements 19.2, 19.3**
def test_swapping_rag_generator_leaves_retrieval_unaffected():
    spy, gen, base = _chat_baseline()
    alt = AltRag()
    spy2, swapped = _ask(SpyRetriever, alt)
    assert spy2.calls == spy.calls and spy2.hits == spy.hits
    assert alt.calls == gen.calls
    assert swapped.answer == base.answer and swapped.citations == base.citations


def test_swapped_rag_output_is_the_stored_answer():
    _, swapped = _ask(lambda real: real, AltRag("different words"))
    assert swapped.answer == "different words" and swapped.citations


def test_real_rag_with_fake_ollama_client_is_a_valid_generator():
    client = FakeOllamaClient([{"answer": "The total is in the invoice.", "used_chunk_indices": [1]}])
    _, swapped = _ask(lambda real: real, OllamaRag(client, PromptRegistry(num_ctx=8192)))
    assert swapped.answer == "The total is in the invoice." and len(client.calls) == 1
