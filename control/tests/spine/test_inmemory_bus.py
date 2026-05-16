"""InMemoryBus: publish/psubscribe with glob, key/value, lock TTL semantics."""

from __future__ import annotations

import time

import pytest

from harness_control import channels
from harness_control.errors import BusError
from harness_control.testing import FakeClock, InMemoryBus


def test_publish_to_exact_match() -> None:
    """Publish delivers to a subscriber whose pattern equals the channel."""
    bus = InMemoryBus()
    sub = bus.psubscribe(channels.OBS_PROPRIO)
    delivered = bus.publish(channels.OBS_PROPRIO, {"seq": 1})
    assert delivered == 1
    out = list(sub)
    assert out == [(channels.OBS_PROPRIO, {"seq": 1})]
    bus.close()


def test_psubscribe_with_glob() -> None:
    """A glob `obs.*` matches `obs.proprio` and `obs.image.cam_1`."""
    bus = InMemoryBus()
    sub = bus.psubscribe(channels.OBS_ALL)
    bus.publish(channels.OBS_PROPRIO, {"seq": 1})
    bus.publish(channels.OBS_IMAGE_CAM_1, {"seq": 1, "path": "x"})
    bus.publish(channels.ACT_CMD, {"seq": 1})  # not matched
    msgs = list(sub)
    assert len(msgs) == 2
    chans = sorted(c for c, _ in msgs)
    assert chans == sorted([channels.OBS_PROPRIO, channels.OBS_IMAGE_CAM_1])
    bus.close()


def test_publish_rejects_non_dict() -> None:
    """publish() raises BusError when payload is not a dict."""
    bus = InMemoryBus()
    with pytest.raises(BusError):
        bus.publish("evt.log", "not a dict")  # type: ignore[arg-type]
    bus.close()


def test_kv_set_get_roundtrip() -> None:
    """set() stores a dict that get() returns; missing keys return None."""
    bus = InMemoryBus()
    assert bus.get("absent") is None
    bus.set("k", {"a": 1})
    assert bus.get("k") == {"a": 1}
    bus.close()


def test_kv_ttl_expires() -> None:
    """A short TTL expires the value (uses real time; tiny sleep)."""
    bus = InMemoryBus()
    bus.set("k", {"x": 1}, ttl_s=0.01)
    time.sleep(0.05)
    assert bus.get("k") is None
    bus.close()


def test_lock_ttl_acquire_and_block() -> None:
    """Lock is exclusive until its TTL elapses."""
    bus = InMemoryBus()
    clock = FakeClock(start=1000.0)
    bus._now = clock.now  # type: ignore[attr-defined]
    assert bus.lock_ttl("trial", seconds=10.0) is True
    assert bus.lock_ttl("trial", seconds=10.0) is False  # held
    clock.advance(11.0)
    assert bus.lock_ttl("trial", seconds=10.0) is True  # expired -> reacquired
    bus.close()


def test_closed_bus_rejects_ops() -> None:
    """Operations after close() raise BusError."""
    bus = InMemoryBus()
    bus.close()
    with pytest.raises(BusError):
        bus.publish("x", {})
    with pytest.raises(BusError):
        bus.set("x", {})


def test_fake_clock_now_and_advance() -> None:
    """FakeClock: now/advance/set are coherent."""
    c = FakeClock(start=1.0)
    assert c.now() == 1.0
    c.advance(0.5)
    assert c.now() == 1.5
    c.set(100.0)
    assert c.now() == 100.0


def test_published_records_every_publish() -> None:
    """`bus.published` is an append-only list of (channel, payload) tuples."""
    bus = InMemoryBus()
    assert bus.published == []
    bus.publish(channels.OBS_PROPRIO, {"seq": 1})
    bus.publish(channels.ACT_CMD, {"seq": 2})  # no subscribers — still recorded
    bus.publish(channels.OBS_PROPRIO, {"seq": 3})
    assert bus.published == [
        (channels.OBS_PROPRIO, {"seq": 1}),
        (channels.ACT_CMD, {"seq": 2}),
        (channels.OBS_PROPRIO, {"seq": 3}),
    ]
    # Payload is copied, not aliased: mutating the original after publish
    # must not affect the recorded entry.
    payload = {"seq": 4}
    bus.publish("evt.log", payload)
    payload["seq"] = 999
    assert bus.published[-1] == ("evt.log", {"seq": 4})
    bus.close()
