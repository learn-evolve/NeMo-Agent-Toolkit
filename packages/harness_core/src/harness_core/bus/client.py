"""Synchronous Redis bus client.

Port of the slice of the legacy `pylib/harness/bus_log.py` and
`skills/low-ingest/skill.py` (now in git history only) that every producer and consumer
needs.

Design notes:
    - Pub/sub has no buffer in Redis; subscribers MUST be registered
      before producers publish (the legacy code calls `pubsub_numsub`
      with a 5 s gate to enforce this). `Bus.wait_for_subscribers`
      implements that pattern.
    - We do not import `redis.asyncio` here; the synchronous client is
      already non-blocking for the workload we care about. Async
      wrappers land in `harness_core.bus.async_client` when the NAT
      bridge needs them.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import redis
from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger(__name__)


def default_redis_url() -> str:
    """Match the legacy HARNESS_REDIS_URL default exactly."""
    return os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")


class InvokeEnvelope(BaseModel):
    """Standard envelope for ctl.agent.<name>.invoke / .buffer."""

    model_config = ConfigDict(extra="forbid")

    channel: str = Field(..., description="Original triggering channel.")
    payload: dict[str, Any] = Field(default_factory=dict)
    trace_id: str | None = None


class Bus:
    """Thin synchronous wrapper around redis.Redis with harness conventions."""

    def __init__(self, url: str | None = None, *, decode_responses: bool = True) -> None:
        self.url = url or default_redis_url()
        self._client = redis.Redis.from_url(self.url, decode_responses=decode_responses)

    # ----- publish ---------------------------------------------------

    def publish(self, channel: str, payload: dict[str, Any]) -> int:
        """Publish a JSON-encoded dict. Returns the subscriber count."""
        return self._client.publish(channel, json.dumps(payload, separators=(",", ":")))

    def publish_invoke(self, target_agent: str, channel: str, payload: dict[str, Any],
                       *, trace_id: str | None = None, buffer: bool = False) -> int:
        """Publish an InvokeEnvelope on ctl.agent.<target_agent>.{invoke,buffer}."""
        envelope = InvokeEnvelope(channel=channel, payload=payload, trace_id=trace_id)
        suffix = "buffer" if buffer else "invoke"
        return self.publish(f"ctl.agent.{target_agent}.{suffix}", envelope.model_dump(exclude_none=True))

    # ----- subscribe -------------------------------------------------

    def wait_for_subscribers(self, channels: list[str], timeout_s: float = 5.0) -> list[str]:
        """Block until every channel has at least one subscriber.

        Returns the list of channels that are STILL missing subscribers
        when timeout_s elapses. Empty list means everything is wired.

        Mirrors the lost-invoke fix from the legacy low-ingest skill: every
        SUBSCRIBE on Redis is racy; you must poll PUBSUB NUMSUB until the
        target subscriber count is non-zero before publishing.
        """
        deadline = time.time() + timeout_s
        pending = list(channels)
        while pending and time.time() < deadline:
            counts = self._client.pubsub_numsub(*pending)
            # pubsub_numsub returns [(channel, count), ...]
            still = [name for (name, n) in counts if n == 0]
            if not still:
                return []
            pending = still
            time.sleep(0.05)
        return pending

    @contextmanager
    def subscribed(self, *channels: str) -> Iterator[redis.client.PubSub]:
        """Subscribe to one or more channels and yield the PubSub handle.

        Caller drives `.listen()`. Auto-cleans on context exit.
        """
        ps = self._client.pubsub(ignore_subscribe_messages=True)
        ps.subscribe(*channels)
        try:
            yield ps
        finally:
            try:
                ps.unsubscribe(*channels)
                ps.close()
            except Exception:
                log.exception("PubSub close failed for %s", channels)

    def psubscribed(self, *patterns: str) -> Iterator[redis.client.PubSub]:
        """Pattern-subscribe helper. Same semantics as `subscribed`."""
        @contextmanager
        def _cm() -> Iterator[redis.client.PubSub]:
            ps = self._client.pubsub(ignore_subscribe_messages=True)
            ps.psubscribe(*patterns)
            try:
                yield ps
            finally:
                try:
                    ps.punsubscribe(*patterns)
                    ps.close()
                except Exception:
                    log.exception("PubSub close failed for %s", patterns)
        return _cm()

    # ----- run loop --------------------------------------------------

    def run_subscriber_loop(self,
                            channel_handlers: dict[str, Callable[[str, dict[str, Any]], None]],
                            *,
                            on_signal_exit: Callable[[], None] | None = None) -> None:
        """Subscribe to every channel and dispatch JSON payloads to handlers.

        Catches SIGINT / SIGTERM so callers do not need to. Each handler
        receives (channel, parsed_json_payload). Non-JSON messages are
        logged and dropped.
        """
        channels = list(channel_handlers.keys())
        stop = False

        def _handle_sig(_signum, _frame):  # type: ignore[no-untyped-def]
            nonlocal stop
            stop = True

        signal.signal(signal.SIGINT, _handle_sig)
        signal.signal(signal.SIGTERM, _handle_sig)

        with self.subscribed(*channels) as ps:
            while not stop:
                msg = ps.get_message(timeout=0.5)
                if msg is None:
                    continue
                channel = msg.get("channel")
                if not isinstance(channel, str):
                    continue
                handler = channel_handlers.get(channel)
                if handler is None:
                    continue
                try:
                    payload = json.loads(msg["data"]) if msg.get("data") else {}
                except (TypeError, ValueError):
                    log.warning("Non-JSON payload on %s; dropped", channel)
                    continue
                try:
                    handler(channel, payload)
                except Exception:
                    log.exception("Handler for %s raised", channel)

        if on_signal_exit is not None:
            try:
                on_signal_exit()
            except Exception:
                log.exception("on_signal_exit raised")

    # ----- key/value helpers (used by the retained-reply pattern) ----

    def setex_json(self, key: str, payload: dict[str, Any], ttl_s: int) -> None:
        self._client.setex(key, ttl_s, json.dumps(payload, separators=(",", ":")))

    def get_json(self, key: str) -> dict[str, Any] | None:
        v = self._client.get(key)
        return None if v is None else json.loads(v)

    # ----- raw access ------------------------------------------------

    @property
    def raw(self) -> redis.Redis:
        """Escape hatch for callers that need a feature not wrapped above."""
        return self._client
