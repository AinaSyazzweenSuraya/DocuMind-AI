"""Property 34: no outbound call carries document content to a non-local host (task 51.2)."""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings, strategies as st

from app.services.agent_runner import make_agent_executor
from app.services.ai.agent import SimpleAgent
from app.services.ai.classify import OllamaClassifier
from app.services.ai.extract import OllamaExtractor
from app.services.ai.ollama_client import OllamaClient
from app.services.ai.prompts.registry import PromptRegistry
from app.services.ai.rag import OllamaRag
from app.services.ai.retrieve import SearchHit
from app.services.job_runner import JobRunner
from app.services.stages.base import StageDeps
from tests.fixtures.fakes import FakeOcrEngine, make_pdf_bytes
from tests.integration.test_pipeline import _settings, _upload

pytestmark = pytest.mark.property

BACKEND = Path(__file__).resolve().parents[2]
OLLAMA_URL = "http://127.0.0.1:11434"
LOCAL = {"127.0.0.1", "::1", "localhost"}


class NetworkRecorder:
    """Records every httpx request (via a MockTransport) and every socket destination attempt."""

    def __init__(self) -> None:
        self.http: list[tuple[str, str]] = []  # (host, body text)
        self.sockets: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.http.append((request.url.host, request.content.decode("utf-8", "replace")))
        body = json.loads(request.content or b"{}")
        prompt = body.get("prompt", "")
        if "document_type" in prompt or "classif" in prompt.lower():
            reply = {"document_type": "invoice", "confidence": 0.95}
        else:
            reply = {"answer": "The total is stated.", "used_chunk_indices": [0], "fields": {}}
        return httpx.Response(200, json={"response": json.dumps(reply)})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def install(self, monkeypatch) -> None:
        def record_addr(address) -> None:
            self.sockets.append(str(address[0]) if isinstance(address, tuple) else str(address))

        def connect(sock, address):
            record_addr(address)
            raise OSError("blocked by test")

        def create_connection(address, *a, **k):
            record_addr(address)
            raise OSError("blocked by test")

        def getaddrinfo(host, *a, **k):
            self.sockets.append(str(host))
            raise socket.gaierror("blocked by test")

        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket.socket, "connect_ex", lambda s, address: (record_addr(address), 1)[1])
        monkeypatch.setattr(socket, "create_connection", create_connection)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    def assert_local_only(self) -> None:
        assert self.http, "the Ollama path was not exercised"
        for host, _ in self.http:
            assert host in LOCAL, f"non-local HTTP destination {host}"
        for dest in self.sockets:
            assert dest in LOCAL, f"non-local socket destination {dest}"


def _real_client(rec: NetworkRecorder) -> OllamaClient:
    return OllamaClient(OLLAMA_URL, "test-model", transport=rec.transport())


def _no_content_to_non_local(rec: NetworkRecorder, marker: str) -> None:
    non_local = [(h, b) for h, b in rec.http if h not in LOCAL]
    assert not [1 for _, body in non_local if marker in body]
    assert not non_local


# Feature: documind-ai, Property 34: No outbound call carries document content to a non-local host
# **Validates: Requirements 18.1, 18.3, 18.8**
def test_full_pipeline_run_only_talks_to_local_ollama(test_db, tmp_path, monkeypatch):
    marker = f"SECRET-{uuid.uuid4().hex}"
    rec = NetworkRecorder()
    rec.install(monkeypatch)
    client = _real_client(rec)
    prompts = PromptRegistry(num_ctx=8192)
    cfg = _settings(tmp_path)
    doc_id, job_id = _upload(test_db, tmp_path, make_pdf_bytes(1), pages=1)
    deps = StageDeps(
        ocr_engine=lambda: FakeOcrEngine(default_text=f"Invoice total {marker}"),
        classifier=lambda: OllamaClassifier(client, prompts),
        extractor=lambda: OllamaExtractor(client, prompts),
    )
    executor = make_agent_executor(cfg, deps, SimpleAgent(0.7), sleep=lambda s: None)
    runner = JobRunner(test_db.session_factory, cfg, executor=executor)
    try:
        runner.enqueue(job_id).result(30)
    finally:
        runner.shutdown(wait=True)
        client.close()
    rec.assert_local_only()
    assert any(marker in body for _, body in rec.http), "document text should reach the local model"
    _no_content_to_non_local(rec, marker)


# Feature: documind-ai, Property 34: No outbound call carries document content to a non-local host
# **Validates: Requirements 18.1, 18.3**
@settings(max_examples=25, deadline=None)
@given(
    text=st.text(alphabet=st.characters(min_codepoint=48, max_codepoint=122), min_size=6, max_size=60),
    question=st.text(alphabet="abcdefghij klmnop", min_size=3, max_size=40),
)
def test_chat_call_only_talks_to_local_ollama(text, question):
    rec = NetworkRecorder()
    client = _real_client(rec)
    hits = [SearchHit("d1", "c1", text, 0.9, page_number=1, original_filename="a.pdf")]
    try:
        answer = OllamaRag(client, PromptRegistry(num_ctx=8192)).answer(question, hits, 5.0)
    finally:
        client.close()
    assert answer is not None
    rec.assert_local_only()
    assert any(json.dumps(text)[1:-1] in body for _, body in rec.http)
    _no_content_to_non_local(rec, text)


_FLAGS = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    # docs/spikes/paddleocr-connectivity.md: exact string "True", read at paddlex import time
    "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
}

_PROBE = r"""
import os, sys, json
from types import SimpleNamespace
for k in %(names)r:
    os.environ.pop(k, None)
import app.main  # must not import any model library
heavy = ("paddleocr", "paddlex", "paddle", "torch", "sentence_transformers", "transformers")
before = [m for m in heavy if m in sys.modules]
from app.core.offline import apply_offline_env
apply_offline_env(SimpleNamespace(OFFLINE_MODE=True))
print(json.dumps({"before": before, "env": {k: os.environ.get(k) for k in %(names)r}}))
"""


def test_offline_flags_set_before_model_libraries_import():
    env = {k: v for k, v in __import__("os").environ.items() if k not in _FLAGS}
    out = subprocess.run(
        [sys.executable, "-c", _PROBE % {"names": list(_FLAGS)}],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout.strip().splitlines()[-1])
    assert data["before"] == [], f"model libraries imported before offline flags: {data['before']}"
    assert data["env"] == _FLAGS


def test_lifespan_applies_offline_env_before_bootstrap_imports():
    src = (BACKEND / "app" / "main.py").read_text(encoding="utf-8")
    apply_at = src.index("apply_offline_env(settings)")
    assert apply_at < src.index("from app import bootstrap")
    assert apply_at < src.index("bootstrap.register_all")
    # No module-level import of a model library in main.py or the offline module.
    for name in ("paddleocr", "torch", "sentence_transformers"):
        assert f"import {name}" not in src
