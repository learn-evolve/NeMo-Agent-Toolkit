"""Bidirectional Redis<->MQTT topic mapping per planning §16.2.

The mapping is bot-id aware: when mirroring a local Redis channel out to
MQTT we substitute ``<src>`` with the local bot id; when ingesting an
MQTT topic we extract ``<src>`` and produce the matching local channel.

Worker-only channels (camera previews, proprio) are tagged so the
SwarmBridge can skip mirroring them while the bot is in WATCHER role.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable


@dataclass(frozen=True)
class TopicMapEntry:
    """One row of the Redis<->MQTT mapping table."""

    redis_pattern: str          # e.g. "swarm.role.*"
    mqtt_template: str          # e.g. "bots/{src}/role/{tail}" or "swarm/user/{tail}"
    worker_only: bool = False   # True for previews/proprio
    qos: int = 0                # MQTT QoS to use on egress


# Tail-matching for "<prefix>.*" on the Redis side. ``tail`` may be empty
# (matches a bare prefix without any suffix).
_TAIL_PAT = re.compile(r"^(?P<prefix>.+)\.\*$")


@dataclass
class TopicMap:
    """Static bidirectional mapping table; lookups are O(rows)."""

    entries: list[TopicMapEntry] = field(default_factory=list)

    @classmethod
    def default(cls) -> "TopicMap":
        """Return the canonical map from planning §16.2."""
        return cls(
            entries=[
                # Narration uses QoS 1: at-least-once delivery.
                TopicMapEntry("swarm.narration.*", "bots/{src}/narration/{tail}", qos=1),
                # Role + turn coordination: QoS 1 — drop = role desync.
                TopicMapEntry("swarm.role.*", "bots/{src}/role/{tail}", qos=1),
                TopicMapEntry("swarm.turn.*", "bots/{src}/turn/{tail}", qos=1),
                # User directives are global (no src), QoS 1.
                TopicMapEntry("swarm.user.*", "swarm/user/{tail}", qos=1),
                # Previews & proprio: only egress while WORKER. QoS 0 — fresh > complete.
                TopicMapEntry("obs.image.cam_1", "bots/{src}/preview/cam_1", worker_only=True, qos=0),
                TopicMapEntry("obs.image.cam_2", "bots/{src}/preview/cam_2", worker_only=True, qos=0),
                TopicMapEntry("obs.proprio", "bots/{src}/proprio", worker_only=True, qos=0),
            ]
        )

    # ------------------------------------------------------------------ patterns
    def redis_patterns(self) -> list[str]:
        """Return the list of distinct Redis psubscribe patterns this map needs."""
        return [e.redis_pattern for e in self.entries]

    def mqtt_subscriptions(self) -> list[tuple[str, int]]:
        """Return (mqtt_filter, qos) tuples for ingest subscriptions."""
        subs: list[tuple[str, int]] = []
        for e in self.entries:
            # Build an MQTT wildcard filter by replacing template slots with `+/#`.
            filt = _template_to_filter(e.mqtt_template)
            subs.append((filt, e.qos))
        return subs

    # ------------------------------------------------------------------ egress
    def redis_to_mqtt(
        self, local_chan: str, src: str, *, is_worker: bool = True
    ) -> tuple[TopicMapEntry, str] | None:
        """Map a local Redis channel to (entry, mqtt_topic); None if not mirrored."""
        for e in self.entries:
            if e.worker_only and not is_worker:
                continue
            tail = _match_redis(e.redis_pattern, local_chan)
            if tail is None:
                continue
            topic = e.mqtt_template.format(src=src, tail=tail)
            # Collapse double or trailing slashes when tail is empty.
            topic = topic.rstrip("/")
            return (e, topic)
        return None

    # ------------------------------------------------------------------ ingest
    def mqtt_to_redis(self, topic: str) -> tuple[TopicMapEntry, str, str | None] | None:
        """Map an MQTT topic to (entry, redis_channel, src_bot_id) if known."""
        for e in self.entries:
            parsed = _match_mqtt(e.mqtt_template, topic)
            if parsed is None:
                continue
            src, tail = parsed
            prefix = _prefix_for(e.redis_pattern)
            chan = f"{prefix}.{tail}" if tail else prefix
            return (e, chan, src)
        return None


# ---------------------------------------------------------------------- helpers
def _prefix_for(redis_pattern: str) -> str:
    """Return the prefix of a ``<prefix>.*`` pattern, or the pattern itself."""
    m = _TAIL_PAT.match(redis_pattern)
    return m.group("prefix") if m else redis_pattern


def _match_redis(pattern: str, channel: str) -> str | None:
    """Return the ``tail`` if ``channel`` matches ``pattern``, else None."""
    m = _TAIL_PAT.match(pattern)
    if m is None:
        return "" if channel == pattern else None
    prefix = m.group("prefix")
    if channel == prefix:
        return ""
    if channel.startswith(prefix + "."):
        return channel[len(prefix) + 1 :]
    return None


def _template_to_filter(template: str) -> str:
    """Convert a topic template into an MQTT wildcard subscription filter."""
    # bots/{src}/role/{tail} -> bots/+/role/#
    out_parts: list[str] = []
    parts = template.split("/")
    for i, part in enumerate(parts):
        if part == "{src}":
            out_parts.append("+")
        elif part == "{tail}":
            # tail is multi-level; always the trailing segment.
            out_parts.append("#")
        else:
            out_parts.append(part)
    # If there's no explicit tail, but the template was for a fixed leaf,
    # leave as-is (e.g. bots/+/proprio).
    if "{tail}" not in template and "#" not in out_parts:
        pass
    return "/".join(out_parts)


def _match_mqtt(template: str, topic: str) -> tuple[str | None, str] | None:
    """Return (src, tail) if ``topic`` matches ``template``, else None."""
    t_parts = template.split("/")
    o_parts = topic.split("/")
    src: str | None = None
    tail_parts: list[str] = []
    has_tail = "{tail}" in t_parts
    # Topic must have at least as many leading parts as template before the tail.
    fixed_len = len(t_parts) - (1 if has_tail else 0)
    if has_tail:
        if len(o_parts) < fixed_len:
            return None
    else:
        if len(o_parts) != len(t_parts):
            return None
    for i, tp in enumerate(t_parts):
        if tp == "{src}":
            if i >= len(o_parts):
                return None
            src = o_parts[i]
        elif tp == "{tail}":
            tail_parts = o_parts[i:]
            break
        else:
            if i >= len(o_parts) or o_parts[i] != tp:
                return None
    tail = ".".join(tail_parts) if tail_parts else ""
    return (src, tail)


def iter_entries(tm: TopicMap) -> Iterable[TopicMapEntry]:
    """Iterate map entries (small wrapper for callers that want the iterator type)."""
    return iter(tm.entries)
