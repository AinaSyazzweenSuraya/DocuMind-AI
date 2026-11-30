import json

import httpx
import pytest

from app.core.errors import LlmUnavailableError
from app.services.ai.ollama_client import LlmUnavailable, OllamaClient


def make(handler, **kw) -> OllamaClient:
    return OllamaClient("http://127.0.0.1:11434", "qwen3:4b-instruct",
                        transport=httpx.MockTransport(handler), **kw)


def test_request_body_and_success():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"response": '{"a": 1}'})

    out = make(handler, num_ctx=8192, keep_alive="30m", think=False).generate_json("hello", 5)
    assert out == '{"a": 1}'
    assert seen["url"] == "http://127.0.0.1:11434/api/generate"
    b = seen["body"]
    assert b["model"] == "qwen3:4b-instruct" and b["prompt"] == "hello"
    assert b["stream"] is False and b["format"] == "json" and b["keep_alive"] == "30m"
    assert b["options"] == {"num_ctx": 8192, "temperature": 0}
    assert b["think"] is False


def test_think_omitted_when_none():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"response": "{}"})

    make(handler, think=None).generate_json("p", 5)
    assert "think" not in seen["body"]


def test_timeout_maps_to_llm_unavailable():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LlmUnavailable):
        make(handler).generate_json("p", 1)


def test_connection_refused_maps_to_llm_unavailable():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LlmUnavailableError):
        make(handler).generate_json("p", 1)


@pytest.mark.parametrize("resp", [httpx.Response(404, json={"error": "model not found"}),
                                  httpx.Response(200, content=b"not json"),
                                  httpx.Response(200, json={"nope": 1})])
def test_bad_status_or_body_maps_to_llm_unavailable(resp):
    with pytest.raises(LlmUnavailableError):
        make(lambda request: resp).generate_json("p", 1)


def test_health_true_and_false():
    assert make(lambda r: httpx.Response(200, json={"models": []})).health() is True
    assert make(lambda r: httpx.Response(500)).health() is False

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    assert make(refuse).health() is False
