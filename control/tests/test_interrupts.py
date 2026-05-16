"""Tests for the Dispatcher (§35)."""

import time

import pytest

from harness_control.interrupts_dispatcher import (
    Dispatcher,
    Interrupt,
    InterruptLevel,
    decel_target,
)


class _Bus:
    """Captures published events."""

    def __init__(self):
        self.events = []

    def publish(self, channel, payload):
        self.events.append((channel, payload))


def _mk(level: int, cause: str = "x", source: str = "test") -> Interrupt:
    """Construct a minimal Interrupt; coerce bare ints to InterruptLevel."""
    return Interrupt(level=InterruptLevel(int(level)), source=source, cause=cause)


def test_level_2_preempts_level_4():
    """A level-2 dispatches before a level-4 already in the queue."""
    bus = _Bus()
    d = Dispatcher(bus)
    seen: list[int] = []
    d.subscribe(9, lambda it: seen.append(int(it.level)))
    # Fire level-4 first so it's queued; then level-2 should jump ahead.
    # But fire() drains automatically when nothing is in-flight; to get the
    # behavior we want, enter an atomic segment so non-emergencies queue.
    d.enter_atomic("grasp_close")
    d.fire(_mk(4, cause="bridge_dropped"))
    d.fire(_mk(5, cause="task_timeout"))
    # Now exit atomic — both should be drained, but in priority order.
    d.fire(_mk(2, cause="peer_abort"))  # emergencies preempt instantly
    # Level 2 should already have been dispatched (it preempts atomic).
    assert 2 in seen
    d.exit_atomic()
    # After exit, level 4 then 5 should fire.
    assert seen.index(4) < seen.index(5)


def test_same_level_fifo():
    """Two interrupts of the same level dispatch in arrival order."""
    bus = _Bus()
    d = Dispatcher(bus)
    seen: list[str] = []
    d.subscribe(9, lambda it: seen.append(it.cause))
    d.enter_atomic("seg")
    d.fire(_mk(4, cause="A"))
    d.fire(_mk(4, cause="B"))
    d.exit_atomic()
    assert seen == ["A", "B"]


def test_cause_dedup_within_100ms_upgrades_level():
    """Same cause within 100 ms upgrades level if new is higher priority."""
    t = [1000.0]

    def clk():
        return t[0]

    bus = _Bus()
    d = Dispatcher(bus, clock=clk)
    captured: list[Interrupt] = []
    d.subscribe(9, lambda it: captured.append(it))
    # First fire: level 4.
    id1 = d.fire(_mk(4, cause="encoder_nan"))
    assert id1 is not None
    t[0] += 0.050  # 50 ms later
    # Second fire: level 1 (higher priority numerically lower).
    id2 = d.fire(_mk(1, cause="encoder_nan"))
    # Same id returned (we upgraded the existing one).
    assert id2 == id1
    # An upgrade event should be logged.
    upgrades = [p for _, p in bus.events if p.get("event") == "interrupt.upgraded"]
    assert len(upgrades) == 1
    assert upgrades[0]["from_level"] == 4
    assert upgrades[0]["to_level"] == 1


def test_cause_dedup_drops_outside_window():
    """Same cause >100 ms later is a fresh interrupt (not coalesced)."""
    t = [1000.0]

    def clk():
        return t[0]

    bus = _Bus()
    d = Dispatcher(bus, clock=clk)
    d.fire(_mk(4, cause="same"))
    t[0] += 1.0
    id2 = d.fire(_mk(4, cause="same"))
    assert id2 is not None
    fired = [p for _, p in bus.events if p.get("event") == "interrupt.fired"]
    assert len(fired) == 2


def test_exact_id_dedup():
    """Exact same id is dropped."""
    bus = _Bus()
    d = Dispatcher(bus)
    it = _mk(4, cause="x")
    it.id = "fixed-id-1"
    assert d.fire(it) == "fixed-id-1"
    # Same id again → dropped.
    again = Interrupt(level=InterruptLevel(4), source="t", cause="x", id="fixed-id-1")
    assert d.fire(again) is None


def test_atomic_segments_queue_level_3_plus():
    """Levels 3–9 wait at atomic boundary; 0–2 preempt instantly."""
    bus = _Bus()
    d = Dispatcher(bus)
    seen: list[int] = []
    d.subscribe(9, lambda it: seen.append(int(it.level)))
    d.enter_atomic("grasp_close")
    # Level-3+ must NOT fire yet.
    d.fire(_mk(3, cause="user_abort"))
    d.fire(_mk(4, cause="fault"))
    assert seen == []
    # A level-2 must preempt despite atomic.
    d.fire(_mk(2, cause="peer_abort"))
    assert seen == [2]
    # After atomic ends, queued interrupts drain in priority order.
    d.exit_atomic()
    assert 3 in seen and 4 in seen
    assert seen.index(3) < seen.index(4)


def test_budget_exhaustion_emits_failure_event():
    """After cap+1 firings, an interrupt.budget_exhausted event is emitted."""
    bus = _Bus()
    d = Dispatcher(bus, budget_caps={1: 2})  # cap for level 1 = 2
    for i in range(3):
        d.fire(_mk(1, cause=f"envelope_{i}"))
    budget_evts = [p for _, p in bus.events if p.get("event") == "interrupt.budget_exhausted"]
    assert len(budget_evts) == 1
    assert budget_evts[0]["level"] == 1
    assert budget_evts[0]["trial_outcome_impact"] == "failure_unstable"


def test_resume_requires_explicit_directive():
    """request_resume only valid in Mode H with a known directive."""
    bus = _Bus()
    d = Dispatcher(bus)
    # Mode H from a level-1 envelope fire.
    d.fire(_mk(1, cause="self_collision"))
    assert d.mode == "H"
    assert d.request_resume("garbage") is False
    refused = [p for _, p in bus.events if p.get("event") == "resume_refused"]
    assert refused, "garbage directive should be refused"
    assert d.request_resume("retry") is True
    assert d.mode is None


def test_decel_profile_generators():
    """decel_target returns sensible outputs for each named profile."""
    q = [1.0, 2.0, 3.0]
    qd = [0.5, -0.5, 0.0]
    # brake_max: q shifted by sign * (qd^2)/(2*J_MAX)
    bm = decel_target("brake_max", q, qd, t_ms_since_trigger=0.0, j_max_decel=10.0)
    assert len(bm) == 3
    # First two joints have non-zero velocities → shifted; third is unchanged.
    assert bm[2] == pytest.approx(3.0)
    # smooth_50ms at t=0 is approximately q + qd * dt; at t=duration, target ≈ q.
    s0 = decel_target("smooth_50ms", q, qd, t_ms_since_trigger=0.0)
    s_end = decel_target("smooth_50ms", q, qd, t_ms_since_trigger=50.0)
    # End must be closer to current pose than start (we're decelerating to zero).
    for i in range(3):
        assert abs(s_end[i] - q[i]) <= abs(s0[i] - q[i]) + 1e-9
    # decel_200ms returns 3-vector.
    d = decel_target("decel_200ms", q, qd, t_ms_since_trigger=100.0)
    assert len(d) == 3
    # retreat without trajectory → hold pose.
    r = decel_target("retreat", q, qd, t_ms_since_trigger=0.0)
    assert r == q


def test_subscribe_filters_by_level():
    """A subscriber with level_min=2 only sees level <= 2."""
    bus = _Bus()
    d = Dispatcher(bus)
    seen: list[int] = []
    d.subscribe(2, lambda it: seen.append(int(it.level)))
    d.fire(_mk(1, cause="a"))
    d.fire(_mk(2, cause="b"))
    d.fire(_mk(4, cause="c"))
    d.fire(_mk(5, cause="d"))
    assert sorted(seen) == [1, 2]
