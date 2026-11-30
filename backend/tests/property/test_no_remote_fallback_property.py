"""Property 35: a failed local component stops processing without a remote fallback (task 51.3)."""
from __future__ import annotations

import ipaddress
import socket
import tempfile
from pathlib import Path

import httpx
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from app.core.errors import LlmUnavailableError
from app.services.agent_runner import make_agent_executor
from app.services.ai.agent import SimpleAgent
from app.services.ai.classify import ClassificationResult
from app.services.ai.embed import EmbeddingError
from app.services.ai.ocr import OcrPageResult
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.retrieve import VectorStoreError
from app.services.indexing_service import Indexer
from app.services.job_runner import JobRunner
from app.services.stages.base import StageDeps
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import (
    FakeClassifier, FakeEmbedder, FakeExtractor, FakeOcrEngine, FakeValidator, InMemoryVectorStore, make_pdf_bytes,
)
from tests.integration.test_chat_flow_integration import _run as _chat_env, _seed as _chat_seed
from tests.integration.test_pipeline import _settings, _snap, _upload

pytestmark = pytest.mark.property

# component -> (stage recorded as failed_stage, fakes that must not be reached afterwards)
PIPELINE_COMPONENTS = {
    "ocr": ("ocr", ("embedder", "classifier", "extractor", "validator")),
    "embedder": ("indexing", ("classifier", "extractor", "validator")),
    "vector_store": ("indexing", ("classifier", "extractor", "validator")),
    "classifier": ("classification", ("extractor", "validator")),
    "extractor": ("extraction", ("validator",)),
}


class NetworkRecorder:
    """Records every socket connect and every real httpx transport request."""

    def __init__(self) -> None:
        self.destinations: list[str] = []

    def install(self, mp: pytest.MonkeyPatch) -> None:
        rec = self
        orig_connect, orig_ex = socket.socket.connect, socket.socket.connect_ex

        def connect(sock, address, *a, **k):  # noqa: ANN001
            rec._note(address)
            return orig_connect(sock, address, *a, **k)

        def connect_ex(sock, address, *a, **k):  # noqa: ANN001
            rec._note(address)
            return orig_ex(sock, address, *a, **k)

        def handle(transport, request):  # noqa: ANN001
            rec.destinations.append(f"httpx:{request.url.host}")
            raise httpx.ConnectError("blocked by test recorder")

        mp.setattr(socket.socket, "connect", connect)
        mp.setattr(socket.socket, "connect_ex", connect_ex)
        mp.setattr(httpx.HTTPTransport, "handle_request", handle)

    def _note(self, address) -> None:  # noqa: ANN001
        if isinstance(address, tuple) and address:
            self.destinations.append(str(address[0]))
        elif address is not None:
            self.destinations.append(str(address))

    def non_loopback(self) -> list[str]:
        bad = []
        for d in self.destinations:
            host = d.removeprefix("httpx:")
            if host == "localhost":
                continue
            try:
                if ipaddress.ip_address(host).is_loopback:
                    continue
            except ValueError:
                pass
            bad.append(d)
        return bad


@pytest.fixture
def net(monkeypatch):
    rec = NetworkRecorder()
    rec.install(monkeypatch)
    return rec


class _FailingOcr(FakeOcrEngine):
    def extract_text(self, image_path, page_number, timeout_s):  # noqa: ANN001
        self.calls.append((Path(image_path), page_number, timeout_s))
        raise RuntimeError("ocr engine crashed")


def _build(component: str, db, tmp: Path):
    embedder = FakeEmbedder(fail_with=EmbeddingError("embedder down") if component == "embedder" else None)
    store = InMemoryVectorStore(fail_with=VectorStoreError("qdrant down") if component == "vector_store" else None)
    fakes = {
        "ocr": _FailingOcr() if component == "ocr" else FakeOcrEngine(default_text="hello"),
        "embedder": embedder,
        "vector_store": store,
        "classifier": FakeClassifier(LlmUnavailable() if component == "classifier"
                                     else ClassificationResult("invoice", 0.95)),
        "extractor": FakeExtractor(LlmUnavailable() if component == "extractor" else None),
        "validator": FakeValidator(),
    }
    fakes["indexer"] = Indexer(db.session_factory, embedder, store, max_chars=500)
    return fakes


def _called(fakes: dict, name: str) -> int:
    return len(fakes[name].calls)


# Feature: documind-ai, Property 35: A failed local component stops processing without a remote fallback
# **Validates: Requirements 18.4, 6.10, 11.8**
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(component=st.sampled_from(sorted(PIPELINE_COMPONENTS)), retries=st.integers(min_value=0, max_value=3))
def test_failed_pipeline_component_fails_stage_without_remote_call(component, retries, net):
    net.destinations.clear()
    expected_stage, downstream = PIPELINE_COMPONENTS[component]
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        doc_id, job_id = _upload(db, tmp, make_pdf_bytes(1), pages=1)
        fakes = _build(component, db, tmp)
        cfg = _settings(tmp)
        cfg.STAGE_MAX_RETRIES = retries
        cfg.INDEX_TIMEOUT_S = 30
        deps = StageDeps(
            ocr_engine=lambda: fakes["ocr"], classifier=lambda: fakes["classifier"],
            extractor=lambda: fakes["extractor"], validator=lambda: fakes["validator"],
            indexer=lambda: fakes["indexer"], vector_store=lambda: InMemoryVectorStore(),  # preprocessing cleanup uses a healthy local store
        )
        runner = JobRunner(
            db.session_factory, cfg,
            executor=make_agent_executor(cfg, deps, SimpleAgent(0.7), sleep=lambda s: None),
        )
        try:
            runner.enqueue(job_id).result(60)
        finally:
            runner.shutdown(wait=True)
        d, j, rows = _snap(db, doc_id, job_id)

        # Processing stopped at the failed stage, which is recorded and shown.
        assert d.status == "FAILED", (d.status, d.last_error)
        assert d.failed_stage == expected_stage and d.last_error
        assert j.status == "failed" and j.stage_progress[expected_stage]["status"] == "failed"
        # The failed component was retried only within the local retry budget (no extra implementation).
        # (an all-pages-failed OCR result is terminal and recorded, not retried)
        attempts = 1 if component == "ocr" else retries + 1
        assert j.stage_progress[expected_stage]["attempts"] == attempts
        failing_calls = {
            "ocr": _called(fakes, "ocr"), "embedder": _called(fakes, "embedder"),
            "classifier": _called(fakes, "classifier"), "extractor": _called(fakes, "extractor"),
        }
        if component in failing_calls:
            assert failing_calls[component] == attempts
        # No later stage ran.
        for name in downstream:
            assert not getattr(fakes[name], "calls", []), name
        assert not any(s in j.stage_progress for s in ("validation",) if expected_stage != "validation")
        # Data stored before the failure is preserved.
        if expected_stage != "ocr":
            assert len(rows) == 1 and rows[0].status == "completed"
    # No remote destination was attempted.
    assert net.non_loopback() == []


_CHAT_FAILURES = {
    "llm": (502, "LLM_UNAVAILABLE"),
    "embedder": (503, "SEARCH_UNAVAILABLE"),
    "vector_store": (503, "SEARCH_UNAVAILABLE"),
}


# Feature: documind-ai, Property 35: A failed local component stops processing without a remote fallback
# **Validates: Requirements 18.4, 6.10, 11.8**
@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(component=st.sampled_from(sorted(_CHAT_FAILURES)), fail_first=st.booleans())
def test_failed_chat_component_returns_error_without_remote_call(component, fail_first, net):
    net.destinations.clear()
    ok = '{"answer": "A [1]", "used_chunk_indices": [1]}'
    llm_script = [LlmUnavailableError("down")] if component == "llm" else [ok]
    with tempfile.TemporaryDirectory() as tmp_name:
        client, app, llm, store, embedder, pages = _chat_env(Path(tmp_name), [1, 2], llm_script)
        with client as c:
            _chat_seed(app, store, embedder, pages)
            if not fail_first:  # a first question succeeds, the component fails on the next one
                llm.responses = [ok, *llm_script] if component == "llm" else [ok]
                first = c.post("/api/chat", json={"question": "invoice total"})
                assert first.status_code == 200, first.text
                llm._i = 0
            if component == "embedder":
                embedder.fail_with = EmbeddingError("embedder down")
            elif component == "vector_store":
                store.fail_with = VectorStoreError("qdrant down")
            calls_before = len(llm.calls)
            if component == "llm" and not fail_first:
                llm.responses = list(llm_script)
            r = c.post("/api/chat", json={"question": "invoice total"})
            status, code = _CHAT_FAILURES[component]
            assert (r.status_code, r.json()["error"]["code"]) == (status, code), r.text
            if component != "llm":  # retrieval failed first: the generator is never reached
                assert len(llm.calls) == calls_before
            else:
                assert len(llm.calls) == calls_before + 1  # one local attempt, no second generator
            app.state.jobs.shutdown(wait=True)
    assert net.non_loopback() == []
