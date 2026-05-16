"""Unit tests for SwarmBridge + TopicMap.

We never touch a real MQTT broker. The paho client is mocked via a fake
client class; we drive ``on_connect`` / ``on_message`` directly and
assert what the bridge publishes back.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace
from unittest import mock

import fakeredis
import pytest

from harness_control.bus_redis import RedisBus
from harness_control.swarm.swarm_bridge import SwarmBridge, _to_json_bytes
from harness_control.swarm.topic_map import TopicMap


# ---------------------------------------------------------------------- topic map
def test_default_topic_map_redis_to_mqtt_swarm_role() -> None:
    """swarm.role.request maps to bots/<src>/role/request."""
    tm = TopicMap.default()
    mapped = tm.redis_to_mqtt("swarm.role.request", src="maurice-01")
    assert mapped is not None
    entry, topic = mapped
    assert topic == "bots/maurice-01/role/request"
    assert entry.qos == 1


def test_default_topic_map_redis_to_mqtt_user_directive() -> None:
    """swarm.user.directive maps to swarm/user/directive (no src in topic)."""
    tm = TopicMap.default()
    mapped = tm.redis_to_mqtt("swarm.user.directive", src="ignored")
    assert mapped is not None
    _entry, topic = mapped
    assert topic == "swarm/user/directive"


def test_default_topic_map_worker_only_filtered() -> None:
    """Preview channels are NOT mirrored when the bot is a watcher."""
    tm = TopicMap.default()
    assert tm.redis_to_mqtt("obs.image.cam_1", "src", is_worker=False) is None
    mapped = tm.redis_to_mqtt("obs.image.cam_1", "src", is_worker=True)
    assert mapped is not None and mapped[1] == "bots/src/preview/cam_1"
    assert mapped[0].qos == 0  # previews QoS 0


def test_default_topic_map_narration_qos1() -> None:
    """Narration mapping uses QoS 1 (at-least-once)."""
    tm = TopicMap.default()
    mapped = tm.redis_to_mqtt("swarm.narration.text", src="m01")
    assert mapped is not None
    assert mapped[0].qos == 1
    assert mapped[1] == "bots/m01/narration/text"


def test_default_topic_map_mqtt_to_redis_inverse() -> None:
    """MQTT topic with bot id reverses to swarm.* with src parsed out."""
    tm = TopicMap.default()
    out = tm.mqtt_to_redis("bots/maurice-02/narration/text")
    assert out is not None
    _entry, chan, src = out
    assert chan == "swarm.narration.text"
    assert src == "maurice-02"


def test_default_topic_map_mqtt_to_redis_user_no_src() -> None:
    """swarm/user/<x> has no src and reverses to swarm.user.<x>."""
    tm = TopicMap.default()
    out = tm.mqtt_to_redis("swarm/user/directive")
    assert out is not None
    _entry, chan, src = out
    assert chan == "swarm.user.directive"
    assert src is None


def test_mqtt_subscriptions_filters_contain_wildcards() -> None:
    """The subscribe-filter list includes wildcards for src and tails."""
    tm = TopicMap.default()
    subs = dict(tm.mqtt_subscriptions())
    assert "bots/+/role/#" in subs
    assert "bots/+/narration/#" in subs
    assert "swarm/user/#" in subs
    assert "bots/+/proprio" in subs
    assert subs["bots/+/narration/#"] == 1  # QoS 1


# ---------------------------------------------------------------------- bridge
class _FakeMqttClient:
    """Minimal stand-in for paho.mqtt.client.Client used in unit tests."""

    def __init__(self) -> None:
        self.publishes: list[tuple[str, bytes, int, bool]] = []
        self.subscriptions: list[tuple[str, int]] = []
        self.will: tuple[str, bytes, int, bool] | None = None
        self.connected: bool = False
        self.on_connect = None
        self.on_message = None
        self.on_disconnect = None

    def will_set(self, topic, payload, qos=0, retain=False):  # noqa: D401
        """Record the last-will message."""
        self.will = (topic, payload if isinstance(payload, bytes) else str(payload).encode(), qos, retain)

    def username_pw_set(self, *_a, **_kw):  # noqa: D401
        """No-op."""
        return None

    def connect(self, host, port, keepalive=30):  # noqa: D401
        """Mark connected and synchronously fire on_connect."""
        self.connected = True
        if self.on_connect is not None:
            self.on_connect(self, None, {}, 0, None)

    def subscribe(self, filt, qos=0):  # noqa: D401
        """Record a subscription tuple."""
        self.subscriptions.append((filt, qos))

    def publish(self, topic, payload=None, qos=0, retain=False):  # noqa: D401
        """Record a publish; payload is normalised to bytes."""
        if payload is not None and not isinstance(payload, (bytes, bytearray)):
            payload = str(payload).encode("utf-8")
        self.publishes.append((topic, bytes(payload or b""), qos, retain))

    def disconnect(self):  # noqa: D401
        """Mark disconnected."""
        self.connected = False

    def loop_forever(self, retry_first_connection=False):  # noqa: D401
        """Block until disconnect() is called (we never call this in tests)."""
        return None

    def loop_stop(self):  # noqa: D401
        """No-op."""
        return None


@pytest.fixture()
def bus() -> RedisBus:
    """Provide a RedisBus backed by fakeredis."""
    return RedisBus(client=fakeredis.FakeStrictRedis())


@pytest.fixture()
def bridge_pieces(bus: RedisBus):
    """Construct a SwarmBridge with a fake MQTT client factory."""
    fake_client = _FakeMqttClient()
    br = SwarmBridge(
        bot_id="maurice-01",
        mqtt_host="ignored",
        mqtt_port=1883,
        bus=bus,
        mqtt_client_factory=lambda: fake_client,
        is_worker=lambda: True,
    )
    # Attach callbacks + simulate a single connect cycle synchronously.
    br._configure_client(fake_client)
    br._mqtt_client = fake_client
    fake_client.connect(br.mqtt_host, br.mqtt_port)
    return SimpleNamespace(bridge=br, client=fake_client)


def test_on_connect_subscribes_and_announces(bridge_pieces) -> None:
    """on_connect subscribes to all map filters and publishes online=true."""
    fc = bridge_pieces.client
    filters = {filt for filt, _ in fc.subscriptions}
    assert "bots/+/role/#" in filters
    assert "swarm/user/#" in filters
    online = [p for p in fc.publishes if p[0] == "bots/maurice-01/online"]
    assert online and online[0][1] == b"true"
    # Will was set with retained false.
    assert fc.will is not None
    assert fc.will[0] == "bots/maurice-01/online"
    assert fc.will[1] == b"false"
    assert fc.will[3] is True  # retain


def test_egress_redis_to_mqtt_swarm_role(bridge_pieces) -> None:
    """A local publish on swarm.role.request lands on bots/<id>/role/request."""
    br = bridge_pieces.bridge
    fc = bridge_pieces.client
    br._egress_redis("swarm.role.request", {"role": "worker"})
    pubs = [p for p in fc.publishes if p[0] == "bots/maurice-01/role/request"]
    assert pubs, f"missing publish; got {fc.publishes}"
    topic, body, qos, _retain = pubs[-1]
    assert json.loads(body.decode("utf-8")) == {"role": "worker"}
    assert qos == 1


def test_egress_drops_non_mapped_channel(bridge_pieces) -> None:
    """A local publish that isn't in the topic map produces no MQTT publish."""
    br = bridge_pieces.bridge
    fc = bridge_pieces.client
    before = len(fc.publishes)
    br._egress_redis("evt.log", {"msg": "hi"})
    after = len(fc.publishes)
    assert before == after


def test_egress_worker_only_skipped_when_watcher(bus: RedisBus) -> None:
    """Preview channels are not mirrored while the bot is a watcher."""
    fc = _FakeMqttClient()
    br = SwarmBridge(
        bot_id="m01",
        mqtt_host="x",
        bus=bus,
        mqtt_client_factory=lambda: fc,
        is_worker=lambda: False,
    )
    br._attach_callbacks(fc)
    br._mqtt_client = fc
    fc.connect("x", 1883)
    fc.publishes.clear()
    br._egress_redis("obs.image.cam_1", {"path": "/tmp/x.jpg"})
    assert all(p[0] != "bots/m01/preview/cam_1" for p in fc.publishes)


def test_egress_when_not_connected_is_noop(bus: RedisBus) -> None:
    """If MQTT isn't connected the bridge drops the egress message silently."""
    fc = _FakeMqttClient()
    br = SwarmBridge(
        bot_id="m01",
        mqtt_host="x",
        bus=bus,
        mqtt_client_factory=lambda: fc,
        is_worker=lambda: True,
    )
    # Note: no connect() call → _connected event not set.
    br._mqtt_client = fc
    br._egress_redis("swarm.role.request", {"role": "worker"})
    assert fc.publishes == []


def test_ingest_mqtt_publishes_to_local_redis(bridge_pieces, bus: RedisBus) -> None:
    """Incoming MQTT messages are mirrored to the local Redis swarm.* channel."""
    br = bridge_pieces.bridge

    received: list[tuple[str, dict]] = []
    ready = threading.Event()
    done = threading.Event()

    def consumer() -> None:
        ready.set()
        for chan, payload in bus.psubscribe("swarm.*"):
            received.append((chan, payload))
            done.set()
            return

    t = threading.Thread(target=consumer, daemon=True)
    t.start()
    ready.wait(timeout=2.0)

    msg = SimpleNamespace(
        topic="bots/maurice-02/narration/text",
        payload=_to_json_bytes({"text": "lower three centimetres"}),
    )
    # Retry a handful of times to win the psubscribe race against fakeredis.
    for _ in range(50):
        br._on_message(bridge_pieces.client, None, msg)
        if done.wait(timeout=0.05):
            break

    assert done.is_set(), f"never got message; received={received}"
    chan, payload = received[0]
    assert chan == "swarm.narration.text"
    assert payload["text"] == "lower three centimetres"
    assert payload["src"] == "maurice-02"


def test_ingest_ignores_self_echo(bridge_pieces) -> None:
    """The bridge must not re-publish a message that came from its own bot id."""
    br = bridge_pieces.bridge
    with mock.patch.object(br.bus, "publish") as pub:
        msg = SimpleNamespace(
            topic="bots/maurice-01/narration/text",
            payload=_to_json_bytes({"text": "echo"}),
        )
        br._on_message(bridge_pieces.client, None, msg)
        pub.assert_not_called()


def test_stop_publishes_offline_and_disconnects(bridge_pieces) -> None:
    """stop() publishes a retained offline message and disconnects."""
    br = bridge_pieces.bridge
    fc = bridge_pieces.client
    br.stop()
    offline = [p for p in fc.publishes if p[0] == "bots/maurice-01/online" and p[1] == b"false"]
    assert offline, f"no offline publish; got {fc.publishes}"
    assert offline[-1][3] is True  # retained
    assert fc.connected is False
