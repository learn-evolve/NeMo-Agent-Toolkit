"""Streaming Claude planner (§37.1, §37.5).

`ClaudePlanner.stream_plan(...)` uses Anthropic's `messages.stream()` with a
single `emit_trial` tool so each emitted ``TrialSpec`` arrives as one
`tool_use` content block. The system prefix is marked with
``cache_control={"type":"ephemeral"}`` to enable prompt caching across runs.
Cancellation is cooperative via a ``threading.Event``.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Iterator

from harness_control.config import settings
from harness_control.errors import LLMError, PlanError
from harness_control.ids import new_exp_id
from harness_control.schemas import TrialSpec

from .prompts import planner_v1


# Anthropic tool spec. The schema mirrors TrialSpec — Claude emits one tool
# call per trial, and we materialize each one into a Pydantic TrialSpec as it
# arrives.
PLAN_EMIT_TOOL: dict[str, Any] = {
    "name": "emit_trial",
    "description": (
        "Emit one TrialSpec for the experiment. Exactly one trial per call. "
        "Trials are consumed by the runner as they stream in."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "trial_id": {"type": "string"},
            "skill": {"type": "string"},
            "skill_version": {"type": "string"},
            "conditions": {"type": "object"},
            "timeout_s": {"type": "integer", "minimum": 1, "default": 45},
            "success_criteria_ref": {"type": "string"},
        },
        "required": ["trial_id", "skill", "skill_version", "conditions"],
    },
}


def _resolve_api_key() -> str:
    """Return the Anthropic API key from env or settings.anthropic_api_key_file."""
    env_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if env_key:
        return env_key
    try:
        cfg = settings()
    except Exception as exc:  # config load failure -> surface as LLMError
        raise LLMError(f"settings unavailable: {exc}") from exc
    key_path = Path(cfg.root) / cfg.anthropic_api_key_file
    if key_path.is_file():
        text = key_path.read_text().strip()
        if text:
            return text
    raise LLMError(
        "ANTHROPIC_API_KEY is not set and "
        f"{key_path} is missing or empty; cannot run ClaudePlanner."
    )


class ClaudePlanner:
    """Stream `TrialSpec`s from Claude via tool-use messages."""

    def __init__(
        self,
        *,
        model: str | None = None,
        max_tokens: int = 8192,
        client: Any | None = None,
        api_key: str | None = None,
    ) -> None:
        """Resolve model + client; defer SDK import so tests can mock it."""
        try:
            cfg = settings()
            self.model = model or cfg.claude_planner_model
        except Exception:
            self.model = model or "claude-opus-4-7"
        self.max_tokens = int(max_tokens)
        self._client = client
        self._api_key = api_key

    # ------------------------------------------------------------------
    # public surface
    # ------------------------------------------------------------------

    def stream_plan(
        self,
        skill: str,
        baseline_version: str,
        intent: str,
        n: int,
        *,
        exp_id: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[TrialSpec]:
        """Yield TrialSpecs as they stream in; closes the stream on cancel."""
        if n <= 0:
            return
        cancel = cancel_event or threading.Event()
        exp = exp_id or new_exp_id()
        client = self._client or self._build_client()
        emitted = 0
        with client.messages.stream(
            model=self.model,
            max_tokens=self.max_tokens,
            system=[
                {
                    "type": "text",
                    "text": planner_v1.SYSTEM,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[
                {
                    "role": "user",
                    "content": planner_v1.user(
                        skill=skill,
                        baseline_version=baseline_version,
                        intent=intent,
                        exp_id=exp,
                        n=n,
                    ),
                }
            ],
            tools=[PLAN_EMIT_TOOL],
        ) as stream:
            for event in stream:
                if cancel.is_set():
                    _safe_close(stream)
                    return
                spec = _spec_from_event(event)
                if spec is None:
                    continue
                emitted += 1
                yield spec
                if emitted >= n:
                    # We asked for n; honor it even if Claude keeps going.
                    _safe_close(stream)
                    return

    def propose(self, skill: str, intent: str, *, n: int = 50) -> list[TrialSpec]:
        """Eager helper that mirrors the Spine ``Planner`` Protocol surface."""
        return list(
            self.stream_plan(
                skill=skill,
                baseline_version="HEAD",
                intent=intent,
                n=n,
            )
        )

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _build_client(self) -> Any:
        """Construct an anthropic.Anthropic client; raise LLMError without a key."""
        try:
            from anthropic import Anthropic  # noqa: PLC0415 — lazy import
        except ImportError as exc:
            raise LLMError(f"anthropic SDK not installed: {exc}") from exc
        key = self._api_key or _resolve_api_key()
        return Anthropic(api_key=key)


def _safe_close(stream: Any) -> None:
    """Best-effort stream.close(); the SDK may raise on already-closed streams."""
    try:
        stream.close()
    except Exception:  # pragma: no cover — close is idempotent in practice
        pass


def _attr(obj: Any, key: str) -> Any:
    """Return obj.key or obj[key] (whichever exists) — supports dict-shaped fakes."""
    val = getattr(obj, key, None)
    if val is None and isinstance(obj, dict):
        val = obj.get(key)
    return val


def _tool_use_input(event: Any, tool_name: str) -> dict[str, Any] | None:
    """Extract the input dict from a finished `tool_use` content block.

    Returns None unless the event represents a closed `tool_use` block whose
    `name` matches `tool_name` and whose `input` is a dict. Accepts both
    SDK-typed events and dict-shaped fakes used by tests.
    """
    etype = _attr(event, "type")
    if etype not in {"content_block_stop", "tool_use", "content_block"}:
        return None
    block = _attr(event, "content_block")
    if block is None:
        return None
    if _attr(block, "type") != "tool_use":
        return None
    if _attr(block, "name") != tool_name:
        return None
    raw = _attr(block, "input")
    return raw if isinstance(raw, dict) else None


def _spec_from_event(event: Any) -> TrialSpec | None:
    """Materialize a TrialSpec from one stream event, or None if not a trial."""
    raw = _tool_use_input(event, "emit_trial")
    if raw is None:
        return None
    try:
        return TrialSpec.model_validate(raw)
    except Exception as exc:  # invalid TrialSpec -> escalate to PlanError
        raise PlanError(f"invalid TrialSpec from Claude: {exc}") from exc
