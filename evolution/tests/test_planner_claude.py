"""ClaudePlanner: mock the Anthropic client; assert streaming + cancel + key handling."""

from __future__ import annotations

import threading
from typing import Any, Iterable

import pytest

from harness_control.errors import LLMError
from harness_control.schemas import TrialSpec

from harness_evolution import ClaudePlanner
from harness_evolution.planner_claude import _spec_from_event


# ---------------------------------------------------------------------------
# Minimal fakes for the Anthropic SDK streaming surface.
# ---------------------------------------------------------------------------


class _FakeBlock:
    """Stand-in for an SDK content_block (tool_use)."""

    def __init__(self, name: str, payload: dict[str, Any]) -> None:
        self.type = "tool_use"
        self.name = name
        self.input = payload


class _FakeEvent:
    """Stand-in for the SDK's stream event with a finished content block."""

    def __init__(self, block: _FakeBlock) -> None:
        self.type = "content_block_stop"
        self.content_block = block


class _FakeStream:
    """Iterable stream object that tracks open/close and cancellation."""

    def __init__(self, events: Iterable[Any]) -> None:
        self._events = list(events)
        self.closed = False
        self.consumed: list[Any] = []

    def __enter__(self) -> "_FakeStream":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.closed = True

    def __iter__(self):
        for ev in self._events:
            if self.closed:
                return
            self.consumed.append(ev)
            yield ev

    def close(self) -> None:
        self.closed = True


class _FakeMessages:
    """Stand-in for ``client.messages``."""

    def __init__(self, events: Iterable[Any]) -> None:
        self._events = list(events)
        self.last_kwargs: dict[str, Any] | None = None
        self.last_stream: _FakeStream | None = None

    def stream(self, **kwargs: Any) -> _FakeStream:
        """Capture kwargs + return a fresh _FakeStream for the call."""
        self.last_kwargs = kwargs
        s = _FakeStream(self._events)
        self.last_stream = s
        return s


class _FakeClient:
    """Stand-in for the anthropic.Anthropic client."""

    def __init__(self, events: Iterable[Any]) -> None:
        self.messages = _FakeMessages(events)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def _trial_payload(i: int, exp_id: str = "exp-A") -> dict[str, Any]:
    """Return a valid TrialSpec-shaped dict."""
    return {
        "trial_id": f"{exp_id}-{i:04d}",
        "skill": "pick_socks",
        "skill_version": "abc1234",
        "conditions": {"object_pose": [0.3, -0.1 + 0.01 * i, 0.05, 0, 0, 0]},
        "timeout_s": 45,
    }


def test_stream_consumed_and_each_tool_use_yields_one_spec() -> None:
    """Every emit_trial tool_use is turned into one TrialSpec."""
    events = [_FakeEvent(_FakeBlock("emit_trial", _trial_payload(i))) for i in range(1, 6)]
    client = _FakeClient(events)
    planner = ClaudePlanner(client=client)
    specs = list(
        planner.stream_plan(
            skill="pick_socks",
            baseline_version="abc1234",
            intent="improve mis-grasp recovery",
            n=5,
            exp_id="exp-A",
        )
    )
    assert len(specs) == 5
    assert all(isinstance(s, TrialSpec) for s in specs)
    # Stream was actually entered and fully consumed.
    assert client.messages.last_stream is not None
    assert len(client.messages.last_stream.consumed) == 5
    # System prompt got cache_control set (prompt caching enabled).
    kwargs = client.messages.last_kwargs
    assert kwargs is not None
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kwargs["tools"][0]["name"] == "emit_trial"


def test_cancel_event_closes_stream_mid_way() -> None:
    """Setting cancel_event before iteration closes the stream and yields nothing."""
    events = [_FakeEvent(_FakeBlock("emit_trial", _trial_payload(i))) for i in range(1, 6)]
    client = _FakeClient(events)
    planner = ClaudePlanner(client=client)
    cancel = threading.Event()
    cancel.set()
    specs = list(
        planner.stream_plan(
            skill="s", baseline_version="v", intent="i", n=5,
            exp_id="exp-A", cancel_event=cancel,
        )
    )
    assert specs == []
    assert client.messages.last_stream is not None
    assert client.messages.last_stream.closed


def test_cancel_after_partial_consumption_closes_stream() -> None:
    """Cancellation mid-stream stops emission and closes the stream."""
    cancel = threading.Event()

    class _Block(_FakeBlock):
        """Trial block that flips cancel_event when it is processed."""

        def __init__(self, name: str, payload: dict[str, Any], i: int) -> None:
            super().__init__(name, payload)
            self._i = i

    events = [_FakeEvent(_Block("emit_trial", _trial_payload(i), i)) for i in range(1, 6)]

    # Wrap stream so we can trip cancel after the second event.
    client = _FakeClient(events)
    planner = ClaudePlanner(client=client)

    seen: list[TrialSpec] = []
    for spec in planner.stream_plan("s", "v", "i", 5, exp_id="exp-A", cancel_event=cancel):
        seen.append(spec)
        if len(seen) == 2:
            cancel.set()
    assert len(seen) == 2
    assert client.messages.last_stream is not None
    assert client.messages.last_stream.closed


def test_emitted_count_caps_at_n() -> None:
    """If Claude over-produces, the planner stops at n and closes the stream."""
    events = [_FakeEvent(_FakeBlock("emit_trial", _trial_payload(i))) for i in range(1, 10)]
    client = _FakeClient(events)
    planner = ClaudePlanner(client=client)
    specs = list(planner.stream_plan("s", "v", "i", 3, exp_id="exp-A"))
    assert len(specs) == 3
    assert client.messages.last_stream is not None
    assert client.messages.last_stream.closed


def test_no_api_key_raises_llm_error(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """No env key and no secret file -> LLMError on first stream attempt."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("HARNESS_ROOT", str(tmp_path))
    monkeypatch.setenv("HARNESS_ANTHROPIC_API_KEY_FILE", "state/secrets/anthropic.txt")
    from harness_control.config import reset_settings_cache
    reset_settings_cache()
    planner = ClaudePlanner()  # no client injected -> will try to build one
    with pytest.raises(LLMError):
        list(planner.stream_plan("s", "v", "i", n=3))


def test_zero_n_yields_no_call() -> None:
    """n<=0 is a no-op; no stream is opened."""
    client = _FakeClient([])
    planner = ClaudePlanner(client=client)
    assert list(planner.stream_plan("s", "v", "i", 0)) == []
    assert client.messages.last_kwargs is None


def test_spec_from_event_ignores_non_tool_use_events() -> None:
    """Random events (text deltas, message_start) are skipped silently."""

    class _Ev:
        """Stand-in for a non-tool-use event."""

        type = "content_block_delta"
        content_block = None

    assert _spec_from_event(_Ev()) is None
