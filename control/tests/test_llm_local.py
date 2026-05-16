"""Unit tests for the LocalLLM clients (OllamaClient + EchoStub).

The OllamaClient is exercised with a fake httpx-shaped client; no real
Ollama server is contacted.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Iterable

import pytest

from harness_control.errors import LLMError
from harness_control.llm_local import EchoStub, LocalLLM, OllamaClient


# ---------------------------------------------------------------------------
# EchoStub
# ---------------------------------------------------------------------------


def test_echostub_satisfies_locallm_protocol() -> None:
    """EchoStub fits the LocalLLM Protocol (structural check)."""
    stub: LocalLLM = EchoStub()
    assert isinstance(stub, LocalLLM)


def test_echostub_returns_canned_body() -> None:
    """The default canned body is valid JSON describing a joint action."""
    body = EchoStub().call("prompt-x")
    parsed = json.loads(body)
    assert parsed["kind"] == "joint"
    assert isinstance(parsed["vec"], list)


def test_echostub_remembers_grammar_arg() -> None:
    """The grammar kwarg round-trips for inspection by tests."""
    stub = EchoStub()
    stub.call("p", grammar="json")
    assert stub.last_grammar == "json"


def test_echostub_can_emit_invalid_body() -> None:
    """`raise_invalid` toggles a non-JSON body for executor parse-failure tests."""
    body = EchoStub(raise_invalid=True).call("p")
    with pytest.raises(json.JSONDecodeError):
        json.loads(body)


def test_echostub_raises_after_n_calls() -> None:
    """`raise_after_n=1` lets the first call succeed and fails the second."""
    stub = EchoStub(raise_after_n=1)
    assert stub.call("p")
    with pytest.raises(LLMError):
        stub.call("p")


def test_echostub_cancel_event_aborts_latent_call() -> None:
    """Setting `cancel_event` before/while waiting raises LLMError."""
    stub = EchoStub(latency_s=0.05)
    ev = threading.Event()
    ev.set()
    with pytest.raises(LLMError):
        stub.call("p", cancel_event=ev)


# ---------------------------------------------------------------------------
# OllamaClient
# ---------------------------------------------------------------------------


class _FakeStreamCM:
    """Context-manager mimicking httpx.Client.stream() output."""

    def __init__(self, lines: Iterable[bytes], status_code: int = 200) -> None:
        self._lines = list(lines)
        self.status_code = status_code

    def __enter__(self) -> "_FakeStreamCM":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def iter_lines(self) -> Iterable[bytes]:
        """Yield each pre-canned line."""
        for line in self._lines:
            yield line


class _FakeHttpClient:
    """Captures the stream() call args and replays the configured response."""

    def __init__(self, lines: Iterable[bytes], status_code: int = 200, raise_on_stream: Exception | None = None) -> None:
        self.lines = list(lines)
        self.status_code = status_code
        self.raise_on_stream = raise_on_stream
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.closed = False

    def stream(self, method: str, url: str, *, json: dict[str, Any] | None = None) -> _FakeStreamCM:
        """Capture call args; return a fake stream context-manager."""
        self.calls.append((method, url, json or {}))
        if self.raise_on_stream is not None:
            raise self.raise_on_stream
        return _FakeStreamCM(self.lines, status_code=self.status_code)

    def close(self) -> None:
        """Mark the client closed."""
        self.closed = True


def _ndjson(*objs: dict[str, Any]) -> list[bytes]:
    """Encode each obj as one ndjson line (bytes)."""
    return [json.dumps(o).encode("utf-8") for o in objs]


def test_ollama_construction_validates_args() -> None:
    """Empty url/model trips a clean LLMError up front."""
    with pytest.raises(LLMError):
        OllamaClient(url="", model="qwen2.5:3b")
    with pytest.raises(LLMError):
        OllamaClient(url="http://x", model="")


def test_ollama_call_assembles_streamed_response() -> None:
    """Concatenates `response` fields from each ndjson chunk."""
    fake = _FakeHttpClient(_ndjson(
        {"response": "{\"kind\":\"jo", "done": False},
        {"response": "int\",\"vec\":[0.0]}", "done": False},
        {"response": "", "done": True},
    ))
    client = OllamaClient(url="http://x", model="qwen2.5:3b", http_client=fake)
    body = client.call("hello", grammar="json")
    parsed = json.loads(body)
    assert parsed["kind"] == "joint"
    # Verify request shape:
    method, url, payload = fake.calls[0]
    assert method == "POST"
    assert url == "http://x/api/generate"
    assert payload["stream"] is True
    assert payload["format"] == "json"
    assert payload["model"] == "qwen2.5:3b"
    assert payload["options"]["num_predict"] == 128


def test_ollama_call_omits_format_when_grammar_is_none() -> None:
    """No `format: json` when grammar kwarg is None."""
    fake = _FakeHttpClient(_ndjson({"response": "x", "done": True}))
    client = OllamaClient(url="http://x", model="m", http_client=fake)
    client.call("hello", grammar=None)
    _m, _u, payload = fake.calls[0]
    assert "format" not in payload


def test_ollama_call_raises_llmerror_on_connection_failure() -> None:
    """Connect-time failures bubble up as LLMError (graceful no-op behavior)."""
    fake = _FakeHttpClient([], raise_on_stream=ConnectionError("nope"))
    client = OllamaClient(url="http://unreachable", model="m", http_client=fake)
    with pytest.raises(LLMError):
        client.call("p")


def test_ollama_call_raises_llmerror_on_http_status() -> None:
    """4xx/5xx upstream responses raise LLMError instead of returning."""
    fake = _FakeHttpClient([], status_code=503)
    client = OllamaClient(url="http://x", model="m", http_client=fake)
    with pytest.raises(LLMError):
        client.call("p")


def test_ollama_call_raises_llmerror_on_bad_ndjson() -> None:
    """Non-JSON ndjson lines are reported, not silently dropped."""
    fake = _FakeHttpClient([b"not-json"])
    client = OllamaClient(url="http://x", model="m", http_client=fake)
    with pytest.raises(LLMError):
        client.call("p")


def test_ollama_call_raises_when_cancel_event_set() -> None:
    """A pre-set cancel_event interrupts streaming and raises LLMError."""
    fake = _FakeHttpClient(_ndjson({"response": "a", "done": False}, {"response": "b", "done": True}))
    client = OllamaClient(url="http://x", model="m", http_client=fake)
    ev = threading.Event()
    ev.set()
    with pytest.raises(LLMError):
        client.call("p", cancel_event=ev)


def test_ollama_call_raises_when_no_chunks_received() -> None:
    """An empty stream is a hard error, not a silent empty response."""
    fake = _FakeHttpClient([])
    client = OllamaClient(url="http://x", model="m", http_client=fake)
    with pytest.raises(LLMError):
        client.call("p")
