"""Cross-bot bridge daemon: local Redis <-> MQTT (planning §16.2, §27.4).

The bridge runs one per bot. It:

* Subscribes locally to ``swarm.*`` (and worker-only ``obs.*`` mirrors) on
  Redis and republishes them to the cross-bot MQTT broker.
* Subscribes on MQTT to ``bots/+/...`` and ``swarm/user/#`` and mirrors
  matching messages back into the local Redis bus on their canonical
  ``swarm.*`` channels.
* Publishes a retained last-will ``bots/<bot_id>/online = "false"`` so
  peers detect drops; on connect it publishes ``"true"``.
* Reconnects on MQTT disconnect with exponential backoff capped at 5 s.

Bytes never traverse MQTT — only JSON payloads (planning §5).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Callable

try:
    import paho.mqtt.client as mqtt  # type: ignore
except ImportError:  # pragma: no cover - exercised when paho missing
    mqtt = None  # type: ignore

from harness_control.bus_redis import RedisBus
from harness_control.errors import BusError
from harness_control.swarm.topic_map import TopicMap

log = logging.getLogger(__name__)

_MAX_BACKOFF_S: float = 5.0
_INITIAL_BACKOFF_S: float = 0.25


def _to_json_bytes(payload: Any) -> bytes:
    """Encode a python object as compact JSON bytes for MQTT egress."""
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    return json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")


def _decode_mqtt_payload(raw: bytes) -> Any:
    """Decode a raw MQTT payload; falls back to a UTF-8 string."""
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        try:
            return raw.decode("utf-8", errors="replace")
        except Exception:  # pragma: no cover - paranoia
            return None


class SwarmBridge:
    """Bridge daemon between local Redis and the cross-bot MQTT broker."""

    def __init__(
        self,
        *,
        bot_id: str,
        mqtt_host: str,
        mqtt_port: int = 1883,
        mqtt_username: str | None = None,
        mqtt_password: str | None = None,
        bus: RedisBus | None = None,
        topic_map: TopicMap | None = None,
        mqtt_client_factory: Callable[..., Any] | None = None,
        is_worker: Callable[[], bool] | None = None,
        keepalive_s: int = 30,
    ) -> None:
        """Construct a bridge; ``bus`` and ``mqtt_client_factory`` are injectable for tests."""
        self.bot_id = bot_id
        self.mqtt_host = mqtt_host
        self.mqtt_port = int(mqtt_port)
        self.mqtt_username = mqtt_username
        self.mqtt_password = mqtt_password
        self.bus: RedisBus = bus if bus is not None else RedisBus.from_settings()
        self.topic_map: TopicMap = topic_map if topic_map is not None else TopicMap.default()
        self._is_worker = is_worker or (lambda: True)
        self._keepalive_s = int(keepalive_s)

        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._mqtt_client: Any | None = None
        self._mqtt_client_factory = mqtt_client_factory or self._default_mqtt_factory
        self._connected = threading.Event()

    @classmethod
    def from_settings(cls) -> "SwarmBridge":
        """Construct from harness_control.config.settings + per-machine env."""
        from harness_control.config import settings  # local import for testability

        host = getattr(settings, "mqtt_host", None) or "127.0.0.1"
        port = int(getattr(settings, "mqtt_port", 1883) or 1883)
        bot_id = getattr(settings, "bot_id", None) or "unknown-bot"
        return cls(
            bot_id=bot_id,
            mqtt_host=host,
            mqtt_port=port,
            mqtt_username=getattr(settings, "mqtt_username", None),
            mqtt_password=getattr(settings, "mqtt_password", None),
        )

    # ------------------------------------------------------------------ mqtt
    def _default_mqtt_factory(self) -> Any:
        """Build a bare paho MQTT client v2 (callbacks + will set separately)."""
        if mqtt is None:
            raise BusError("paho-mqtt is not installed")
        client_id = f"swarm-bridge-{self.bot_id}"
        try:
            return mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
                clean_session=True,
            )
        except (AttributeError, TypeError):  # pragma: no cover - paho <2
            return mqtt.Client(client_id=client_id)  # type: ignore

    def _configure_client(self, client: Any) -> None:
        """Apply auth, last-will, and callbacks to a freshly built MQTT client."""
        if self.mqtt_username:
            try:
                client.username_pw_set(self.mqtt_username, self.mqtt_password or "")
            except Exception:  # pragma: no cover - defensive
                pass
        # Retained last will so peers see us drop.
        will_topic = f"bots/{self.bot_id}/online"
        try:
            client.will_set(will_topic, payload="false", qos=1, retain=True)
        except Exception:  # pragma: no cover - defensive
            pass
        self._attach_callbacks(client)

    def _attach_callbacks(self, client: Any) -> None:
        """Wire on_connect / on_message / on_disconnect handlers."""
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect

    def _on_connect(self, client: Any, _userdata: Any, _flags: Any, *args: Any) -> None:
        """MQTT on_connect handler — subscribe and announce online."""
        # paho v2: (client, userdata, flags, reason_code, properties)
        # paho v1: (client, userdata, flags, rc)
        for filt, qos in self.topic_map.mqtt_subscriptions():
            try:
                client.subscribe(filt, qos=qos)
            except Exception as exc:  # pragma: no cover - subscribe rarely fails
                log.warning("mqtt subscribe %s failed: %s", filt, exc)
        try:
            client.publish(f"bots/{self.bot_id}/online", payload="true", qos=1, retain=True)
        except Exception:  # pragma: no cover
            pass
        self._connected.set()
        log.info("swarm-bridge mqtt connected as %s", self.bot_id)

    def _on_disconnect(self, *_args: Any, **_kwargs: Any) -> None:
        """MQTT on_disconnect handler — clear the connected flag."""
        self._connected.clear()
        log.warning("swarm-bridge mqtt disconnected")

    def _on_message(self, _client: Any, _userdata: Any, msg: Any) -> None:
        """MQTT on_message handler — translate ingress to a local Redis publish."""
        try:
            topic = msg.topic
            payload = _decode_mqtt_payload(msg.payload or b"")
            self._ingest_mqtt(topic, payload)
        except Exception as exc:  # pragma: no cover - defensive
            log.error("on_message failed: %s", exc)

    # ------------------------------------------------------------------ flow
    def _ingest_mqtt(self, topic: str, payload: Any) -> None:
        """Translate an MQTT message into a local Redis publish on swarm.*."""
        mapped = self.topic_map.mqtt_to_redis(topic)
        if mapped is None:
            return
        _entry, redis_chan, src = mapped
        # Skip our own echo (defensive — broker may not loop, but be safe).
        if src is not None and src == self.bot_id:
            return
        envelope: Any
        if isinstance(payload, dict):
            envelope = dict(payload)
            envelope.setdefault("src", src)
        else:
            envelope = {"src": src, "data": payload}
        try:
            self.bus.publish(redis_chan, envelope)
        except BusError as exc:
            log.warning("redis publish from mqtt failed: %s", exc)

    def _egress_redis(self, redis_chan: str, payload: Any) -> None:
        """Translate a local Redis message into an MQTT publish."""
        mapped = self.topic_map.redis_to_mqtt(
            redis_chan, self.bot_id, is_worker=self._is_worker()
        )
        if mapped is None:
            return
        entry, topic = mapped
        client = self._mqtt_client
        if client is None or not self._connected.is_set():
            log.debug("mqtt not connected; dropping %s -> %s", redis_chan, topic)
            return
        try:
            client.publish(topic, payload=_to_json_bytes(payload), qos=entry.qos)
        except Exception as exc:
            log.warning("mqtt publish %s failed: %s", topic, exc)

    # ------------------------------------------------------------------ workers
    def _redis_loop(self) -> None:
        """Background loop: psubscribe to mapped Redis patterns, egress to MQTT."""
        patterns = self.topic_map.redis_patterns()
        # Join multiple patterns by subscribing to each one sequentially using a
        # combined-pattern shim: redis-py supports passing many to psubscribe but
        # our Bus iface takes one — so use a thread per pattern.
        threads: list[threading.Thread] = []
        for pat in patterns:
            t = threading.Thread(
                target=self._psubscribe_one, args=(pat,), daemon=True, name=f"shim-{pat}"
            )
            t.start()
            threads.append(t)
        for t in threads:
            t.join()

    def _psubscribe_one(self, pattern: str) -> None:
        """Drain a single Redis pattern subscription until stop is signalled."""
        try:
            for chan, payload in self.bus.psubscribe(pattern):
                if self._stop.is_set():
                    return
                self._egress_redis(chan, payload)
        except BusError as exc:
            log.warning("psubscribe %s failed: %s", pattern, exc)

    def _mqtt_loop(self) -> None:
        """MQTT loop with capped exponential reconnect (planning §27.4)."""
        backoff = _INITIAL_BACKOFF_S
        while not self._stop.is_set():
            client = self._mqtt_client_factory()
            self._configure_client(client)
            self._mqtt_client = client
            try:
                client.connect(self.mqtt_host, self.mqtt_port, keepalive=self._keepalive_s)
            except Exception as exc:
                log.warning("mqtt connect failed: %s — retry in %.2fs", exc, backoff)
                if self._stop.wait(backoff):
                    return
                backoff = min(_MAX_BACKOFF_S, backoff * 2)
                continue
            backoff = _INITIAL_BACKOFF_S
            try:
                client.loop_forever(retry_first_connection=False)
            except Exception as exc:  # pragma: no cover - net failure mid-run
                log.warning("mqtt loop_forever raised: %s", exc)
            finally:
                self._connected.clear()
            if self._stop.is_set():
                return
            # Reconnect path.
            log.info("mqtt reconnecting in %.2fs", backoff)
            if self._stop.wait(backoff):
                return
            backoff = min(_MAX_BACKOFF_S, backoff * 2)

    # ------------------------------------------------------------------ lifecycle
    def run(self) -> None:
        """Block: start MQTT + Redis pump threads and wait for stop()."""
        self._stop.clear()
        t_mqtt = threading.Thread(target=self._mqtt_loop, name="swarm-mqtt", daemon=True)
        t_redis = threading.Thread(target=self._redis_loop, name="swarm-redis", daemon=True)
        self._threads = [t_mqtt, t_redis]
        for t in self._threads:
            t.start()
        try:
            while not self._stop.is_set():
                self._stop.wait(1.0)
        finally:
            self.stop()

    def stop(self) -> None:
        """Signal shutdown; disconnect MQTT; close Redis client; no-op if already stopped."""
        if self._stop.is_set() and not self._threads:
            return
        self._stop.set()
        client = self._mqtt_client
        if client is not None:
            try:
                client.publish(
                    f"bots/{self.bot_id}/online", payload="false", qos=1, retain=True
                )
            except Exception:  # pragma: no cover
                pass
            try:
                client.disconnect()
            except Exception:  # pragma: no cover
                pass
            try:
                client.loop_stop()
            except Exception:  # pragma: no cover
                pass
        try:
            self.bus.close()
        except Exception:  # pragma: no cover
            pass
        self._threads = []
