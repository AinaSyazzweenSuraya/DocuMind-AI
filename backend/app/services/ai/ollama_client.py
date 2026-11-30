"""Local Ollama client (task 21.1, design 5).

One pooled ``httpx.Client`` talks to ``OLLAMA_BASE_URL`` only. Prompts and responses are never
logged. Transport failures, timeouts, non-2xx answers and malformed bodies raise
``LlmUnavailableError``.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.core.errors import LlmUnavailableError

__all__ = ["OllamaClient", "LlmUnavailable"]

LlmUnavailable = LlmUnavailableError


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        num_ctx: int = 8192,
        keep_alive: str = "30m",
        think: bool | None = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._think = think
        self._client = httpx.Client(base_url=base_url.rstrip("/"), transport=transport)

    @classmethod
    def from_settings(cls, settings: Any, *, transport: httpx.BaseTransport | None = None) -> "OllamaClient":
        return cls(
            settings.OLLAMA_BASE_URL,
            settings.OLLAMA_MODEL,
            num_ctx=settings.OLLAMA_NUM_CTX,
            keep_alive=settings.OLLAMA_KEEP_ALIVE,
            think=settings.OLLAMA_THINK,
            transport=transport,
        )

    def _payload(self, prompt: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "keep_alive": self._keep_alive,
            "options": {"num_ctx": self._num_ctx, "temperature": 0},
        }
        if self._think is not None:
            body["think"] = self._think
        return body

    def generate_json(self, prompt: str, timeout_s: float) -> str:
        """Return the raw ``response`` string of ``/api/generate``."""
        try:
            resp = self._client.post("/api/generate", json=self._payload(prompt), timeout=timeout_s)
            resp.raise_for_status()
            data = resp.json()
        except httpx.TimeoutException as exc:
            raise LlmUnavailableError("The language model timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise LlmUnavailableError(
                f"The language model returned HTTP {exc.response.status_code}."
            ) from None
        except (httpx.RequestError, ValueError) as exc:
            raise LlmUnavailableError() from exc
        text = data.get("response") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise LlmUnavailableError("The language model returned an unexpected response.")
        return text

    def health(self, timeout_s: float = 2.0) -> bool:
        try:
            return self._client.get("/api/tags", timeout=timeout_s).status_code == 200
        except httpx.HTTPError:
            return False

    def warm_up(self, timeout_s: float = 120.0) -> None:
        """Load the model into memory with a one-token generate call (honours ``keep_alive``)."""
        body = self._payload("ok")
        body.pop("format", None)
        body["options"] = {**body["options"], "num_predict": 1}
        try:
            self._client.post("/api/generate", json=body, timeout=timeout_s).raise_for_status()
        except httpx.TimeoutException as exc:
            raise LlmUnavailableError("The language model timed out.") from exc
        except httpx.HTTPError as exc:
            raise LlmUnavailableError() from exc

    def close(self) -> None:
        self._client.close()
