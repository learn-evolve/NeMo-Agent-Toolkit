"""Tests for CordTracker."""

import math

from harness_control.cord_state import CordTracker


class _Bus:
    """Minimal capturing bus for cord events."""

    def __init__(self):
        self.events = []

    def publish(self, channel, payload):
        self.events.append((channel, payload))


def test_720_deg_rotation_fires_warn():
    """720° = 4π → warn event published."""
    bus = _Bus()
    tr = CordTracker(bus, warn_rad=4 * math.pi, abort_rad=8 * math.pi)
    # Build up rotation in many steps to ensure we cross the threshold cleanly.
    for _ in range(720):
        tr.update(math.radians(1.0))
    channels = [c for c, _ in bus.events]
    assert any(c.endswith("cord.warn") for c in channels)
    # And no abort yet at 720°.
    assert not any(c.endswith("cord.abort") for c in channels)


def test_1440_deg_rotation_fires_abort_default():
    """1440° = 8π → abort threshold reached."""
    bus = _Bus()
    tr = CordTracker(bus, warn_rad=4 * math.pi, abort_rad=8 * math.pi)
    # Use a slightly larger step so float accumulation doesn't undershoot 8π.
    for _ in range(1441):
        tr.update(math.radians(1.0))
    channels = [c for c, _ in bus.events]
    assert any(c.endswith("cord.abort") for c in channels)


def test_1080_deg_aborts_under_moderate_preset():
    """Under moderate (warn=4π, abort=6π) 1080° = 6π triggers abort."""
    bus = _Bus()
    tr = CordTracker(bus, warn_rad=4 * math.pi, abort_rad=6 * math.pi)
    for _ in range(1080):
        tr.update(math.radians(1.0))
    channels = [c for c, _ in bus.events]
    assert any(c.endswith("cord.abort") for c in channels)


def test_reset_zeros_state_and_fires_reset_event():
    """reset() zeros wrap, clears latched warn/abort flags, fires CORD_RESET."""
    bus = _Bus()
    tr = CordTracker(bus, warn_rad=4 * math.pi, abort_rad=8 * math.pi)
    for _ in range(720):
        tr.update(math.radians(1.0))
    assert abs(tr.wrap_rad) > 4 * math.pi - 1e-3
    tr.reset()
    assert tr.wrap_rad == 0.0
    channels = [c for c, _ in bus.events]
    assert any(c.endswith("cord.reset") for c in channels)
    # After reset, warn must be able to fire again.
    bus.events.clear()
    for _ in range(720):
        tr.update(math.radians(1.0))
    assert any(c.endswith("cord.warn") for c, _ in bus.events)


def test_confidence_decays_over_time():
    """Confidence drops as simulated clock advances."""
    t = [1000.0]

    def clk():
        return t[0]

    bus = _Bus()
    tr = CordTracker(bus, warn_rad=4 * math.pi, abort_rad=8 * math.pi, clock=clk)
    assert tr.confidence == 1.0
    t[0] += 600.0  # one half-life
    c1 = tr.confidence
    assert 0.45 < c1 < 0.55
    t[0] += 600.0  # two half-lives total
    c2 = tr.confidence
    assert c2 < c1
    assert 0.20 < c2 < 0.30


def test_warn_does_not_fire_twice():
    """Warn fires once, doesn't repeat on every update past threshold."""
    bus = _Bus()
    tr = CordTracker(bus, warn_rad=4 * math.pi, abort_rad=8 * math.pi)
    for _ in range(720):
        tr.update(math.radians(1.0))
    warn_count = sum(1 for c, _ in bus.events if c.endswith("cord.warn"))
    # Push past threshold further.
    for _ in range(60):
        tr.update(math.radians(1.0))
    warn_count_after = sum(1 for c, _ in bus.events if c.endswith("cord.warn"))
    assert warn_count == warn_count_after == 1
