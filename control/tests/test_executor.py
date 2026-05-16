"""End-to-end tests for FastExecutor with EchoStub + InMemoryBus + FakeClock.

Covers:
- 10 Hz emission (synchronous tick path)
- Soft-late path emits an `llm.late` event but still publishes the chunk
- Hard-late path cancels the call and falls back to the previous chunk
- Invalid-JSON fallback emits `llm.invalid` and republishes plan.next
- One-call-in-flight rule: a new tick cancels the prior call
- ActionChunk schema-conformance of every published chunk
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import pytest

from harness_control.channels import ACT_CHUNK, ACT_CMD, EVT_LOG
from harness_control.errors import LLMError
from harness_control.executor import FastExecutor
from harness_control.llm_local import EchoStub
from harness_control.schemas import Action, ActionChunk, Plan
from harness_control.testing import (
    FakeClock,
    InMemoryBus,
    sample_observation_frame,
    sample_plan,
)


def _events(bus: InMemoryBus, channel: str) -> list[dict[str, Any]]:
    """Return every payload published on `channel`."""
    return [payload for ch, payload in bus.published if ch == channel]


def _events_of_kind(bus: InMemoryBus, event_name: str) -> list[dict[str, Any]]:
    """Return EVT_LOG payloads with `event == event_name`."""
    return [p for ch, p in bus.published if ch == EVT_LOG and p.get("event") == event_name]


def _make_obs(seq: int):
    """Mint an obs frame at the requested seq."""
    obs = sample_observation_frame()
    return obs.model_copy(update={"seq": seq})


# ---------------------------------------------------------------------------
# Tick-rate + happy path
# ---------------------------------------------------------------------------


def test_tick_emits_action_chunk_on_act_chunk_channel() -> None:
    """One synchronous tick → one ACT_CHUNK + one ACT_CMD."""
    bus = InMemoryBus()
    llm = EchoStub()
    plan = sample_plan()
    ex = FastExecutor(bus=bus, llm=llm, plan=plan, skill="wave", skill_version="0.0.1")
    chunk = ex.tick(_make_obs(seq=10), plan)
    assert isinstance(chunk, ActionChunk)
    chunks = _events(bus, ACT_CHUNK)
    cmds = _events(bus, ACT_CMD)
    assert len(chunks) == 1
    assert len(cmds) == 1
    # Each published chunk must validate against the schema.
    ActionChunk.model_validate(chunks[0])
    Action.model_validate(cmds[0])


def test_ten_ticks_yield_ten_chunks_consistent_with_10hz() -> None:
    """Driving ten synchronous ticks publishes exactly ten chunks."""
    bus = InMemoryBus()
    plan = sample_plan()
    ex = FastExecutor(bus=bus, llm=EchoStub(), plan=plan, fast_loop_hz=10.0)
    for i in range(10):
        ex.tick(_make_obs(seq=i), plan)
    assert len(_events(bus, ACT_CHUNK)) == 10


def test_chunk_records_obs_seq() -> None:
    """The emitted chunk's `issued_at_seq` matches the obs seq passed in."""
    bus = InMemoryBus()
    ex = FastExecutor(bus=bus, llm=EchoStub(), plan=sample_plan())
    ex.tick(_make_obs(seq=42), sample_plan())
    chunk = ActionChunk.model_validate(_events(bus, ACT_CHUNK)[0])
    assert chunk.issued_at_seq == 42


def test_history_buffer_caps_at_three() -> None:
    """After 5 ticks, the internal history has at most 3 entries."""
    bus = InMemoryBus()
    ex = FastExecutor(bus=bus, llm=EchoStub(), plan=sample_plan(), history_max=3)
    for i in range(5):
        ex.tick(_make_obs(seq=i), sample_plan())
    # Access via name-mangled-free private — same module, no mangling.
    assert len(ex._history) <= 3  # noqa: SLF001


# ---------------------------------------------------------------------------
# Soft / hard budget paths
# ---------------------------------------------------------------------------


def test_soft_late_path_still_publishes_chunk_and_emits_llm_late(monkeypatch: pytest.MonkeyPatch) -> None:
    """A call exceeding the soft budget logs `llm.late` but still publishes a chunk."""
    monkeypatch.setenv("HARNESS_LLM_SOFT_BUDGET_MS", "1")
    monkeypatch.setenv("HARNESS_LLM_HARD_BUDGET_MS", "500")
    bus = InMemoryBus()
    # latency 30 ms > soft budget 1 ms, < hard budget 500 ms
    llm = EchoStub(latency_s=0.030)
    ex = FastExecutor(bus=bus, llm=llm, plan=sample_plan())
    ex.tick(_make_obs(seq=1), sample_plan())
    assert _events_of_kind(bus, "llm.late"), "soft-late should emit llm.late"
    # Chunk still got published.
    assert _events(bus, ACT_CHUNK)


def test_hard_late_path_falls_back_to_previous_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    """A call exceeding hard budget is cancelled; we re-emit the prior chunk."""
    monkeypatch.setenv("HARNESS_LLM_SOFT_BUDGET_MS", "1")
    monkeypatch.setenv("HARNESS_LLM_HARD_BUDGET_MS", "10")
    bus = InMemoryBus()
    # First call: fast & valid; second call: slow (will hard-late + cancel).
    llm = _SwitchableStub(
        bodies=[json.dumps({"kind": "joint", "vec": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "ttl_ms": 200, "rationale": "go"})],
        slow_latency_s=0.250,  # > hard budget
    )
    ex = FastExecutor(bus=bus, llm=llm, plan=sample_plan())
    ex.tick(_make_obs(seq=1), sample_plan())
    first_count = len(_events(bus, ACT_CHUNK))
    ex.tick(_make_obs(seq=2), sample_plan())  # this one hard-lates
    late_events = _events_of_kind(bus, "llm.late")
    assert any(e["data"].get("tag") == "hard_late" for e in late_events)
    # Even on hard-late we still publish a (fallback) chunk.
    assert len(_events(bus, ACT_CHUNK)) > first_count


# ---------------------------------------------------------------------------
# Invalid JSON
# ---------------------------------------------------------------------------


def test_invalid_json_emits_llm_invalid_and_falls_back_to_plan_next() -> None:
    """Malformed JSON → `llm.invalid` log + fallback chunk (plan.next)."""
    bus = InMemoryBus()
    llm = EchoStub(raise_invalid=True)
    plan = sample_plan()
    ex = FastExecutor(bus=bus, llm=llm, plan=plan)
    ex.tick(_make_obs(seq=1), plan)
    invalid = _events_of_kind(bus, "llm.invalid")
    assert invalid, "expected one llm.invalid event"
    # A chunk was still published (with plan.next as the fallback target).
    chunks = _events(bus, ACT_CHUNK)
    assert chunks
    chunk = ActionChunk.model_validate(chunks[-1])
    assert chunk.targets[0].vec == plan.waypoints[0]


# ---------------------------------------------------------------------------
# One-call-in-flight rule (§37.4)
# ---------------------------------------------------------------------------


def test_new_tick_cancels_prior_inflight_call() -> None:
    """A still-running prior call is cancelled before a new one starts."""
    bus = InMemoryBus()
    llm = _SlowStub(latency_s=0.5)
    ex = FastExecutor(bus=bus, llm=llm, plan=sample_plan())

    # Manually drive: simulate a stale in-flight by injecting one before the tick.
    from harness_control.executor import _InFlightCall  # private, intentional
    prev = _InFlightCall(started_at=0.0, obs_seq=1)
    prev_thread = threading.Thread(
        target=lambda: prev.cancel_event.wait(timeout=2.0), daemon=True
    )
    prev.thread = prev_thread
    prev_thread.start()
    ex._inflight = prev  # noqa: SLF001
    assert prev.alive()

    # Override the hard budget so we don't actually wait.
    ex._hard_ms = 1  # noqa: SLF001
    ex._soft_ms = 1  # noqa: SLF001
    ex.tick(_make_obs(seq=2), sample_plan())

    assert prev.cancel_event.is_set(), "prior in-flight should have been cancelled"
    cancelled = _events_of_kind(bus, "llm.cancelled")
    assert cancelled, "expected llm.cancelled event"


# ---------------------------------------------------------------------------
# Schema conformance
# ---------------------------------------------------------------------------


def test_every_emitted_chunk_validates_against_schema() -> None:
    """Every payload on ACT_CHUNK validates as a real ActionChunk."""
    bus = InMemoryBus()
    ex = FastExecutor(bus=bus, llm=EchoStub(), plan=sample_plan())
    for i in range(20):
        ex.tick(_make_obs(seq=i), sample_plan())
    for payload in _events(bus, ACT_CHUNK):
        ActionChunk.model_validate(payload)


def test_action_published_alongside_chunk_uses_first_target() -> None:
    """The ACT_CMD payload mirrors the chunk's first ChunkTarget."""
    bus = InMemoryBus()
    ex = FastExecutor(bus=bus, llm=EchoStub(), plan=sample_plan())
    ex.tick(_make_obs(seq=11), sample_plan())
    chunk = ActionChunk.model_validate(_events(bus, ACT_CHUNK)[0])
    action = Action.model_validate(_events(bus, ACT_CMD)[0])
    assert action.vec == chunk.targets[0].vec
    assert action.kind == chunk.targets[0].kind


# ---------------------------------------------------------------------------
# Helpers — local stubs
# ---------------------------------------------------------------------------


class _SwitchableStub:
    """Returns one canned body the first time, then sleeps for `slow_latency_s`."""

    def __init__(self, bodies: list[str], slow_latency_s: float) -> None:
        """Configure responses."""
        self._bodies = list(bodies)
        self._slow_latency_s = float(slow_latency_s)
        self._i = 0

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
        """Return the next canned body, or sleep on subsequent calls."""
        if self._i < len(self._bodies):
            body = self._bodies[self._i]
            self._i += 1
            return body
        deadline = time.monotonic() + self._slow_latency_s
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise LLMError("cancelled")
            time.sleep(0.005)
        return json.dumps({"kind": "joint", "vec": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "ttl_ms": 200, "rationale": "slow"})


class _SlowStub:
    """Always sleeps `latency_s` before returning. Useful to exercise hard-late."""

    def __init__(self, latency_s: float) -> None:
        """Set the per-call sleep duration."""
        self._latency_s = float(latency_s)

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
        """Sleep, then return a canned JSON action."""
        deadline = time.monotonic() + self._latency_s
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise LLMError("cancelled")
            time.sleep(0.005)
        return json.dumps({"kind": "joint", "vec": [0.0] * 6, "ttl_ms": 200, "rationale": "ok"})
