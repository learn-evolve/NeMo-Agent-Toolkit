"""Local-LLM clients used by the fast executor (planning §26, §37.2, §37.3).

Defines:
- `LocalLLM` Protocol (the runtime-checkable contract; mirrors `contracts.LocalLLM`
  but adds the streaming `call()` shape the executor depends on).
- `OllamaClient` — streams `POST /api/generate` via httpx. Grammar plumbed via the
  `grammar` kwarg: `grammar == "json"` sets Ollama's `format: "json"`; otherwise
  generation is unconstrained.
- `EchoStub` — returns a canned `ActionChunk`-shaped JSON string for testing.

The `call()` method is the canonical entry point used by `FastExecutor`. It
returns the full assembled response string; cancellation is handled by the
caller via `cancel_event` (see §37.4 — one-call-in-flight rule).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Protocol, runtime_checkable

from harness_control.errors import LLMError


@runtime_checkable
class LocalLLM(Protocol):
    """Runtime-checkable Protocol for the fast-tier LLM (planning §26.1)."""

    def call(
        self,
        prompt: str,
        *,
        num_predict: int = 128,
        temperature: float = 0.4,
        grammar: str | None = None,
        cancel_event: threading.Event | None = None,
        timeout_s: float = 1.0,
    ) -> str:
        """Return the model's response string. Raises LLMError on transport failure."""


# ---------------------------------------------------------------------------
# EchoStub — for tests and offline runs
# ---------------------------------------------------------------------------


_CANNED_JOINT_ACTION = {
    "kind": "joint",
    "vec": [0.0, 0.1, -0.2, 0.0, 0.0, 0.0],
    "primitive": None,
    "ttl_ms": 200,
    "rationale": "echo-stub canned action",
}


class EchoStub:
    """Returns a canned JSON action body for `call()`; configurable per-test."""

    def __init__(
        self,
        response: dict[str, Any] | str | None = None,
        *,
        latency_s: float = 0.0,
        raise_invalid: bool = False,
        raise_after_n: int | None = None,
    ) -> None:
        """Configure the canned reply.

        - `response`: dict serialized to JSON, or a raw string body. Defaults to
          a safe canned joint action.
        - `latency_s`: how long `call()` blocks before returning (use with FakeClock).
        - `raise_invalid`: when True, returns malformed JSON ('not-json').
        - `raise_after_n`: when set, the (n+1)-th call raises LLMError.
        """
        if response is None:
            self._body: str = json.dumps(_CANNED_JOINT_ACTION)
        elif isinstance(response, str):
            self._body = response
        else:
            self._body = json.dumps(response)
        self._latency_s = float(latency_s)
        self._raise_invalid = bool(raise_invalid)
        self._raise_after_n = raise_after_n
        self._calls = 0
        self.last_prompt: str | None = None
        self.last_grammar: str | None = None

    def call(
        self,
        prompt: str,
        *,
        num_predict: int = 128,
        temperature: float = 0.4,
        grammar: str | None = None,
        cancel_event: threading.Event | None = None,
        timeout_s: float = 1.0,
    ) -> str:
        """Return the canned body (or raise) — see __init__ flags."""
        self._calls += 1
        self.last_prompt = prompt
        self.last_grammar = grammar
        if self._raise_after_n is not None and self._calls > self._raise_after_n:
            raise LLMError("EchoStub configured to fail after N calls")
        if self._latency_s:
            # Bounded sleep that respects cancel_event so tests don't hang.
            deadline = time.monotonic() + self._latency_s
            while time.monotonic() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    raise LLMError("cancelled")
                time.sleep(min(0.005, deadline - time.monotonic()))
        if cancel_event is not None and cancel_event.is_set():
            raise LLMError("cancelled")
        if self._raise_invalid:
            return "this-is-not-json"
        return self._body


# ---------------------------------------------------------------------------
# OllamaClient — streams /api/generate (planning §37.2)
# ---------------------------------------------------------------------------


class OllamaClient:
    """Streaming client for Ollama's `POST /api/generate`.

    Construction never makes network calls; the URL is validated lazily at
    `call()` time. Connection failures surface as `LLMError`.
    """

    def __init__(
        self,
        url: str,
        model: str,
        *,
        http_client: Any | None = None,
    ) -> None:
        """Bind to an Ollama endpoint; `http_client` is injectable for tests."""
        if not url:
            raise LLMError("OllamaClient: empty url")
        if not model:
            raise LLMError("OllamaClient: empty model")
        self._url = url.rstrip("/")
        self._model = model
        self._http = http_client  # accept any pre-built httpx.Client for tests

    @property
    def url(self) -> str:
        """Return the configured Ollama base URL."""
        return self._url

    @property
    def model(self) -> str:
        """Return the configured Ollama model tag."""
        return self._model

    def _payload(
        self,
        prompt: str,
        *,
        num_predict: int,
        temperature: float,
        grammar: str | None,
    ) -> dict[str, Any]:
        """Build the JSON body for POST /api/generate."""
        body: dict[str, Any] = {
            "model": self._model,
            "prompt": prompt,
            "stream": True,
            "options": {
                "num_predict": int(num_predict),
                "temperature": float(temperature),
            },
        }
        if grammar == "json":
            body["format"] = "json"
        return body

    def call(
        self,
        prompt: str,
        *,
        num_predict: int = 128,
        temperature: float = 0.4,
        grammar: str | None = None,
        cancel_event: threading.Event | None = None,
        timeout_s: float = 1.0,
    ) -> str:
        """Stream `/api/generate`; assemble and return the response text.

        Raises `LLMError` on any transport/decode failure. Cancellation via
        `cancel_event` closes the stream and raises `LLMError("cancelled")`.
        """
        try:
            import httpx  # lazy import
        except Exception as exc:  # pragma: no cover - environment lacks httpx
            raise LLMError(f"httpx not available: {exc}") from exc

        client = self._http
        owns_client = False
        if client is None:
            try:
                client = httpx.Client(timeout=timeout_s)
                owns_client = True
            except Exception as exc:  # pragma: no cover
                raise LLMError(f"failed to build httpx.Client: {exc}") from exc

        body = self._payload(
            prompt, num_predict=num_predict, temperature=temperature, grammar=grammar
        )
        endpoint = f"{self._url}/api/generate"

        chunks: list[str] = []
        try:
            try:
                stream_cm = client.stream("POST", endpoint, json=body)
            except Exception as exc:
                raise LLMError(f"ollama connect failed: {exc}") from exc
            try:
                with stream_cm as response:
                    status = getattr(response, "status_code", 200)
                    if status >= 400:
                        raise LLMError(f"ollama HTTP {status}")
                    for line in response.iter_lines():
                        if not line:
                            continue
                        if cancel_event is not None and cancel_event.is_set():
                            raise LLMError("cancelled")
                        try:
                            obj = json.loads(line)
                        except Exception as exc:
                            raise LLMError(f"ollama bad ndjson chunk: {exc}") from exc
                        piece = obj.get("response", "")
                        if piece:
                            chunks.append(piece)
                        if obj.get("done"):
                            break
            except LLMError:
                raise
            except Exception as exc:
                raise LLMError(f"ollama stream failed: {exc}") from exc
        finally:
            if owns_client:
                try:
                    client.close()
                except Exception:  # pragma: no cover
                    pass

        if not chunks:
            raise LLMError("ollama returned empty stream")
        return "".join(chunks)


__all__ = ["LocalLLM", "EchoStub", "OllamaClient"]
