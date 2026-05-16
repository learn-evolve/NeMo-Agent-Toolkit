"""LoggingTee fan-out + no-credentials no-op tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import pytest

from harness_logging.tee import LoggingTee
from harness_logging.wandb_sink import WandbSink


class CapturingSink:
    """Test sink that just records every entry it receives."""

    def __init__(self) -> None:
        self.events: list[Mapping[str, Any]] = []
        self.stopped = False

    def handle(self, entry: Mapping[str, Any]) -> None:
        self.events.append(dict(entry))

    def stop(self) -> None:
        self.stopped = True


def _entry(seq: int, event: str = "trial.success") -> dict:
    """Build a minimal entry."""
    return {
        "ts": "2026-05-16T00:00:00Z",
        "level": "info",
        "comp": "t",
        "event": event,
        "trial_id": "t",
        "seq": seq,
        "data": {"outcome": "success"},
    }


def test_fanout_every_subscriber_sees_each_event(tmp_path: Path) -> None:
    """Each registered sink + the JSONL writer receive every delivered event."""
    s1, s2 = CapturingSink(), CapturingSink()
    tee = LoggingTee(jsonl_path=tmp_path / "log.jsonl", sinks=[s1, s2])
    for i in range(3):
        tee.deliver(_entry(i))
    tee.stop()
    assert len(s1.events) == 3
    assert len(s2.events) == 3
    assert s1.stopped and s2.stopped
    dated = next(tmp_path.glob("log.*.jsonl"))
    lines = dated.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 3
    assert json.loads(lines[0])["seq"] == 0


def test_wandb_no_key_is_noop(tmp_path: Path) -> None:
    """Without API key, WandbSink.start() returns False and handle() is silent."""
    sink = WandbSink(exp_id="exp-noop", key_path=tmp_path / "nope.txt")
    assert sink.start() is False
    # Must not raise even though wandb is not initialised.
    sink.handle(_entry(0))
    sink.stop()


def test_sink_failure_does_not_kill_tee(tmp_path: Path) -> None:
    """A buggy sink doesn't prevent other sinks from receiving the event."""

    class Broken:
        def handle(self, _entry: Mapping[str, Any]) -> None:
            raise RuntimeError("broken")

        def stop(self) -> None:
            pass

    good = CapturingSink()
    tee = LoggingTee(jsonl_path=tmp_path / "log.jsonl", sinks=[Broken(), good])
    tee.deliver(_entry(0))
    tee.stop()
    assert len(good.events) == 1


def test_run_without_bus_returns(tmp_path: Path) -> None:
    """``run()`` with no bus is a no-op (Spine integration not required)."""
    tee = LoggingTee(jsonl_path=tmp_path / "log.jsonl")
    tee.run()  # Should return immediately without blocking.
    tee.stop()
