"""Smoke-test the Protocol surface: methods exist + runtime-checkable ones work."""

from __future__ import annotations

from typing import Any

import pytest

from harness_control.contracts import (
    Bus,
    EpisodeWriter,
    Executor,
    FeedbackDaemon,
    InterruptDispatcher,
    IPCTransport,
    LocalLLM,
    LogSink,
    Planner,
    PlanManager,
    Robot,
    RoleAgent,
    SafetyChecker,
    Sensor,
    Shm,
    Skill,
    SwarmTransport,
    VoiceSTT,
    VoiceTTS,
    WatcherAgent,
)
from harness_control.testing import InMemoryBus


_EXPECTED_METHODS = {
    Bus: ("publish", "psubscribe", "get", "set", "lock_ttl", "close"),
    Shm: ("write_jpeg", "read_jpeg", "gc", "close"),
    Sensor: ("latest", "start", "stop"),
    Robot: ("send", "home", "emergency_stop"),
    Planner: ("propose",),
    Executor: ("tick",),
    Skill: ("perceive", "plan", "act", "success", "failure", "on_attempt_end"),
    EpisodeWriter: ("open", "append", "close"),
    LogSink: ("emit", "flush", "close"),
    IPCTransport: ("send", "poll", "archive"),
    SafetyChecker: ("check",),
    VoiceTTS: ("say", "silence"),
    VoiceSTT: ("listen", "stop"),
    FeedbackDaemon: ("tick",),
    SwarmTransport: ("publish", "subscribe", "close"),
    RoleAgent: ("role", "yield_role"),
    WatcherAgent: ("narrate",),
    LocalLLM: ("complete",),
    PlanManager: ("current", "amend"),
    InterruptDispatcher: ("fire", "subscribe", "current"),
}


@pytest.mark.parametrize(
    "proto,methods", list(_EXPECTED_METHODS.items()), ids=[p.__name__ for p in _EXPECTED_METHODS]
)
def test_protocol_has_expected_methods(proto: Any, methods: tuple[str, ...]) -> None:
    """Each Protocol declares the methods we'd expect to find on it."""
    for m in methods:
        assert hasattr(proto, m), f"{proto.__name__} is missing {m}"


def test_bus_runtime_checkable_accepts_inmemory_bus() -> None:
    """InMemoryBus structurally satisfies the Bus Protocol."""
    bus = InMemoryBus()
    assert isinstance(bus, Bus)
    bus.close()


def test_bus_runtime_checkable_rejects_random_object() -> None:
    """A bare object is not a Bus."""
    assert not isinstance(object(), Bus)


def test_interrupt_dispatcher_runtime_checkable() -> None:
    """A minimal duck-typed object satisfies InterruptDispatcher."""

    class Tiny:
        def fire(self, interrupt: Any) -> None: ...
        def subscribe(self, level_min: Any, callback: Any) -> None: ...
        def current(self) -> Any:
            return None

    assert isinstance(Tiny(), InterruptDispatcher)
