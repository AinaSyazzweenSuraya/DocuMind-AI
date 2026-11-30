"""Live Ollama test (task 21.1). Fails, never skips, when local Ollama or the model is missing.

Run: pytest tests/live/test_ollama_live.py -m live -s
"""
import json

import pytest

from app.services.ai.ollama_client import OllamaClient

pytestmark = pytest.mark.live


def test_real_local_model_returns_json():
    client = OllamaClient("http://127.0.0.1:11434", "qwen3:4b-instruct", num_ctx=8192, think=False)
    try:
        assert client.health(timeout_s=2.0), "Ollama is not reachable at http://127.0.0.1:11434"
        raw = client.generate_json('Reply with the JSON object {"ok": true} and nothing else.', timeout_s=120)
        assert isinstance(json.loads(raw), dict)
    finally:
        client.close()
