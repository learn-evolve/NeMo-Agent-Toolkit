"""Tests for live_sweep."""

import pytest

from harness_control.live_sweep import live_sweep, SafetyError


class _Bus:
    """Captures published events."""

    def __init__(self):
        self.events = []

    def publish(self, channel, payload):
        self.events.append((channel, payload))


class _Verdict:
    """Light stand-in for SafetyVerdict."""

    def __init__(self, kind="ok", reason=""):
        self.kind = kind
        self.reason = reason


class _Bridge:
    """Mock bridge with optional safety / obs / send hooks."""

    def __init__(self, verdict_kind="ok", obs=None):
        self._verdict = _Verdict(verdict_kind, reason="mock_abort" if verdict_kind == "abort" else "")
        self._obs = obs
        self.commands = []

    def safety_verdict(self, joint, delta):
        return self._verdict

    def latest_obs(self):
        return self._obs

    def send_delta(self, joint, delta):
        self.commands.append((joint, delta))


def _no_sleep(_):
    """Replace time.sleep in tests."""
    return None


def test_live_sweep_reaches_max_when_unblocked():
    """No safety/event blocks → cumulative magnitude reaches max_rad."""
    bus, br = _Bus(), _Bridge()
    out = live_sweep(bus, br, joint="j5", direction=1, max_rad=0.10,
                     step_rad=0.02, hz=0, sleep_fn=_no_sleep)
    assert out["reason"] == "max_reached"
    assert out["ticks"] == 5
    assert abs(out["total_rad"] - 0.10) < 1e-9


def test_live_sweep_stops_on_on_event_true():
    """on_event returning True halts the sweep."""
    bus, br = _Bus(), _Bridge(obs={"object_moved": True})
    out = live_sweep(
        bus, br, joint="j5", direction=1, max_rad=10.0, step_rad=0.02,
        hz=0, on_event=lambda obs: bool(obs and obs.get("object_moved")),
        sleep_fn=_no_sleep,
    )
    assert out["reason"] == "on_event"
    assert out["ticks"] == 1
    assert abs(out["total_rad"] - 0.02) < 1e-9


def test_live_sweep_stops_on_safety_abort():
    """A bridge.safety_verdict() returning abort halts before any motion."""
    bus, br = _Bus(), _Bridge(verdict_kind="abort")
    out = live_sweep(bus, br, joint="j5", direction=-1, max_rad=1.0,
                     step_rad=0.02, hz=0, sleep_fn=_no_sleep)
    assert out["reason"].startswith("safety_abort")
    assert out["ticks"] == 0
    assert out["total_rad"] == 0.0
    # No command should have been sent.
    assert br.commands == []


def test_live_sweep_rejects_bad_direction():
    """Direction must be ±1."""
    bus, br = _Bus(), _Bridge()
    with pytest.raises(SafetyError):
        live_sweep(bus, br, joint="j5", direction=0, max_rad=1.0,
                   step_rad=0.02, hz=0, sleep_fn=_no_sleep)


def test_live_sweep_emits_done_event():
    """A done event is published with totals."""
    bus, br = _Bus(), _Bridge()
    live_sweep(bus, br, joint="j5", direction=1, max_rad=0.04, step_rad=0.02,
               hz=0, sleep_fn=_no_sleep)
    done = [p for c, p in bus.events if p.get("event") == "live_sweep.done"]
    assert len(done) == 1
    assert done[0]["reason"] == "max_reached"
    assert done[0]["ticks"] == 2
