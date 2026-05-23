"""Bus client unit tests using fakeredis (no real Redis required).

These cover the publish + InvokeEnvelope shape + retained-key helpers.
The subscriber-loop is exercised by integration tests in
harness_test (Phase 1b) since it needs SIGINT handling.
"""

from __future__ import annotations

import json

import fakeredis
import pytest

from harness_core.bus import Bus, InvokeEnvelope


@pytest.fixture
def bus() -> Bus:
    b = Bus.__new__(Bus)
    b.url = "fakeredis://"
    b._client = fakeredis.FakeRedis(decode_responses=True)
    return b


def test_publish_returns_subscriber_count(bus):
    n = bus.publish("evt.test", {"hello": "world"})
    assert n == 0  # no subscribers


def test_publish_invoke_uses_correct_channel(bus):
    ps = bus.raw.pubsub(ignore_subscribe_messages=True)
    ps.subscribe("ctl.agent.high-planner.invoke")
    # drain initial subscribe ack
    while ps.get_message(timeout=0.05):
        pass

    bus.publish_invoke("high-planner", "ctl.trial.start", {"trial_id": "t1"}, trace_id="tr1")
    msg = ps.get_message(timeout=1.0)
    assert msg is not None
    body = json.loads(msg["data"])
    env = InvokeEnvelope.model_validate(body)
    assert env.channel == "ctl.trial.start"
    assert env.trace_id == "tr1"
    assert env.payload == {"trial_id": "t1"}


def test_publish_invoke_buffer_suffix(bus):
    ps = bus.raw.pubsub(ignore_subscribe_messages=True)
    ps.subscribe("ctl.agent.mid-corrector.buffer")
    while ps.get_message(timeout=0.05):
        pass

    bus.publish_invoke("mid-corrector", "evt.log", {"x": 1}, buffer=True)
    msg = ps.get_message(timeout=1.0)
    assert msg is not None
    assert msg["channel"] == "ctl.agent.mid-corrector.buffer"


def test_setex_get_json_roundtrip(bus):
    bus.setex_json("ctl.agent.llm-leaf.reply:corr-1", {"text": "hi"}, ttl_s=60)
    assert bus.get_json("ctl.agent.llm-leaf.reply:corr-1") == {"text": "hi"}


def test_get_json_missing_returns_none(bus):
    assert bus.get_json("does-not-exist") is None
