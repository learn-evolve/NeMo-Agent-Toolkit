"""Claude (Anthropic) thin client used by the slow tier (planning §37.1).

`ClaudeClient` is a lazy-import wrapper around the official `anthropic` SDK.
- Streams responses via `messages.stream()`.
- Prompt caching applied to the system prefix (`cache_control: ephemeral`).
- If `anthropic` is not installed, `LLMError` is raised the first time a call
  is attempted — construction itself is cheap and never imports the SDK.
"""

from __future__ import annotations

from typing import Any, Iterator

from harness_control.errors import LLMError


class ClaudeClient:
    """Streaming Anthropic client. Lazy-imports the SDK on first call."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        max_tokens: int = 8192,
        client: Any | None = None,
    ) -> None:
        """Build a client bound to `model`. `client` is injectable for tests.

        `api_key` is forwarded to `anthropic.Anthropic(api_key=...)`; if None,
        the SDK falls back to the `ANTHROPIC_API_KEY` env var.
        """
        if not model:
            raise LLMError("ClaudeClient: empty model")
        self._model = model
        self._api_key = api_key
        self._max_tokens = int(max_tokens)
        self._client = client  # pre-built anthropic.Anthropic() for tests

    @property
    def model(self) -> str:
        """Return the bound Claude model id."""
        return self._model

    def _get_client(self) -> Any:
        """Lazy-init the SDK client; raise LLMError if SDK missing."""
        if self._client is not None:
            return self._client
        try:
            import anthropic  # noqa: WPS433 (lazy)
        except Exception as exc:
            raise LLMError(f"anthropic SDK not installed: {exc}") from exc
        try:
            self._client = anthropic.Anthropic(api_key=self._api_key)
        except Exception as exc:
            raise LLMError(f"failed to build anthropic.Anthropic(): {exc}") from exc
        return self._client

    @staticmethod
    def _cached_system(system: str | list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Wrap `system` as a cache-control'd text block (planning §37.1)."""
        if isinstance(system, str):
            return [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ]
        # Caller may pass a fully-formed list — pass through.
        return system

    def stream(
        self,
        *,
        system: str | list[dict[str, Any]],
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield event dicts from `messages.stream()` with prompt caching.

        Each event is a `{type, ...}` dict mirrored from the SDK; callers
        inspect `event.type` for `content_block_start`, `content_block_delta`,
        `tool_use`, etc. (See planning §37.1.)
        """
        sdk = self._get_client()
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": int(max_tokens or self._max_tokens),
            "system": self._cached_system(system),
            "messages": messages,
        }
        if tools:
            kwargs["tools"] = tools
        try:
            stream_cm = sdk.messages.stream(**kwargs)
        except Exception as exc:
            raise LLMError(f"anthropic stream init failed: {exc}") from exc
        try:
            with stream_cm as stream:
                for event in stream:
                    yield event
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(f"anthropic stream failed: {exc}") from exc

    def complete(
        self,
        *,
        system: str | list[dict[str, Any]],
        prompt: str,
        max_tokens: int | None = None,
    ) -> str:
        """Drain a stream into a single response string (non-tool-use path)."""
        messages = [{"role": "user", "content": prompt}]
        chunks: list[str] = []
        for event in self.stream(system=system, messages=messages, max_tokens=max_tokens):
            etype = getattr(event, "type", None) or (
                event.get("type") if isinstance(event, dict) else None
            )
            if etype == "content_block_delta":
                delta = getattr(event, "delta", None) or (
                    event.get("delta") if isinstance(event, dict) else None
                )
                text = None
                if delta is not None:
                    text = getattr(delta, "text", None) or (
                        delta.get("text") if isinstance(delta, dict) else None
                    )
                if text:
                    chunks.append(text)
        if not chunks:
            raise LLMError("anthropic stream produced no text deltas")
        return "".join(chunks)


__all__ = ["ClaudeClient"]
