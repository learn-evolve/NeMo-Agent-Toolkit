"""Unit tests for ``harness_control.bus_redis.RedisBus`` using fakeredis."""

from __future__ import annotations

import threading
import time

import fakeredis
import pytest

from harness_control.bus_redis import RedisBus, _decode, _encode
from harness_control.errors import BusError


@pytest.fixture()
def bus() -> RedisBus:
    """Provide a RedisBus backed by an in-memory fakeredis instance."""
    return RedisBus(client=fakeredis.FakeStrictRedis())


def test_encode_decode_roundtrip_dict() -> None:
    """JSON encode/decode preserves dict payloads."""
    payload = {"trial": "0001", "seq": 7, "ok": True}
    assert _decode(_encode(payload).encode("utf-8")) == payload


def test_encode_rejects_unsupported_type() -> None:
    """Encoding an unsupported object raises BusError."""

    class _Foo:
        pass

    with pytest.raises(BusError):
        _encode(_Foo())


def test_publish_psubscribe_roundtrip(bus: RedisBus) -> None:
    """Publishing a dict on a glob-matching channel reaches the psubscribe iterator."""
    received: list[tuple[str, dict]] = []
    ready = threading.Event()
    done = threading.Event()

    def consumer() -> None:
        ready.set()
        for chan, payload in bus.psubscribe("obs.*"):
            received.append((chan, payload))
            done.set()
            return

    t = threading.Thread(target=consumer, daemon=True)
    t.start()
    ready.wait(timeout=2.0)
    # Give the subscriber time to actually register before the publish lands.
    for _ in range(50):
        if bus.publish("obs.proprio", {"x": 1, "y": 2}) > 0:
            break
        time.sleep(0.02)
    assert done.wait(timeout=2.0), f"never received message; got={received}"
    t.join(timeout=1.0)
    assert received and received[0][0] == "obs.proprio"
    assert received[0][1] == {"x": 1, "y": 2}


def test_get_set_with_ex(bus: RedisBus) -> None:
    """SET with ``ex`` and GET round-trips a JSON-decoded value."""
    assert bus.set("k1", {"v": 42}, ex=60) is True
    assert bus.get("k1") == {"v": 42}
    assert bus.get("k_missing") is None


def test_lock_ttl_prevents_double_acquire(bus: RedisBus) -> None:
    """lock_ttl acquires once; second caller fails until release or TTL expiry."""
    tok = bus.lock_ttl("trial.lock", ttl_s=60)
    assert tok is not None
    assert bus.lock_ttl("trial.lock", ttl_s=60) is None
    assert bus.unlock("trial.lock", tok) is True
    # Now reacquire succeeds.
    tok2 = bus.lock_ttl("trial.lock", ttl_s=60)
    assert tok2 is not None and tok2 != tok


def test_lock_ttl_auto_releases(bus: RedisBus) -> None:
    """A held lock can be re-acquired after TTL expires (fakeredis ticks via time)."""
    tok = bus.lock_ttl("k.expiry", ttl_s=1)
    assert tok is not None
    # fakeredis honours expiry on access; sleep just over TTL.
    time.sleep(1.1)
    assert bus.lock_ttl("k.expiry", ttl_s=1) is not None


def test_unlock_other_token_is_noop(bus: RedisBus) -> None:
    """Unlock must not release a key held by another token (atomic compare)."""
    tok = bus.lock_ttl("k.other", ttl_s=60)
    assert tok is not None
    assert bus.unlock("k.other", "different-token") is False
    # Original holder still holds.
    assert bus.lock_ttl("k.other", ttl_s=60) is None
