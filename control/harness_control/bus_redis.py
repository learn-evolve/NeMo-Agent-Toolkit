"""Concrete Redis-backed implementation of the harness Bus interface.

Implements the abstract :class:`harness_control.bus_iface.Bus` using
redis-py (sync). JSON-encodes payloads, supports glob psubscribe, simple
key get/set, and SET-NX-EX locks. Reconnect on transient errors uses
exponential backoff capped at 5 s, per planning §5 / §27.4.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Iterator, Mapping

try:
    import redis  # type: ignore
    from redis.exceptions import ConnectionError as _RedisConnError, RedisError as _RedisError
except ImportError:  # pragma: no cover - exercised only when redis missing
    redis = None  # type: ignore
    _RedisConnError = Exception  # type: ignore
    _RedisError = Exception  # type: ignore

try:
    from pydantic import BaseModel  # type: ignore
except ImportError:  # pragma: no cover
    BaseModel = None  # type: ignore

from harness_control.bus_iface import Bus
from harness_control.errors import BusError

log = logging.getLogger(__name__)

_MAX_BACKOFF_S: float = 5.0
_INITIAL_BACKOFF_S: float = 0.1


def _encode(payload: Any) -> str:
    """Serialise a dict or pydantic BaseModel to a JSON string."""
    if BaseModel is not None and isinstance(payload, BaseModel):
        return payload.model_dump_json()
    if isinstance(payload, (dict, list, str, int, float, bool)) or payload is None:
        return json.dumps(payload, separators=(",", ":"), default=str)
    raise BusError(f"unsupported payload type: {type(payload).__name__}")


def _decode(raw: Any) -> Any:
    """Decode a Redis bytes/str payload to its JSON object form (best-effort)."""
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


class RedisBus(Bus):
    """Redis pub/sub Bus. Thread-safe for distinct method calls only."""

    def __init__(
        self,
        url: str = "redis://127.0.0.1:6379/0",
        *,
        client: Any | None = None,
        connect_timeout_s: float = 2.0,
        max_backoff_s: float = _MAX_BACKOFF_S,
    ) -> None:
        """Construct a RedisBus pointing at ``url`` (or wrap an existing client)."""
        if redis is None and client is None:
            raise BusError("redis-py is not installed and no client was provided")
        self._url = url
        self._connect_timeout_s = connect_timeout_s
        self._max_backoff_s = max_backoff_s
        self._client: Any = client if client is not None else self._connect()

    @classmethod
    def from_settings(cls) -> "RedisBus":
        """Construct a RedisBus using values from harness_control.config.settings."""
        from harness_control.config import settings  # local import for testability

        url = getattr(settings, "redis_url", None) or "redis://127.0.0.1:6379/0"
        return cls(url=url)

    # ------------------------------------------------------------------ internal
    def _connect(self) -> Any:
        """Open a fresh Redis client. Wraps connection errors as BusError."""
        try:
            return redis.from_url(  # type: ignore[union-attr]
                self._url,
                socket_connect_timeout=self._connect_timeout_s,
                decode_responses=False,
            )
        except _RedisError as exc:  # pragma: no cover - depends on real redis
            raise BusError(f"redis connect failed: {exc}") from exc

    def _with_reconnect(self, fn, *args, **kwargs):
        """Run ``fn`` retrying transient ConnectionErrors with capped backoff."""
        backoff = _INITIAL_BACKOFF_S
        while True:
            try:
                return fn(*args, **kwargs)
            except _RedisConnError as exc:
                log.warning("redis transient error: %s — retry in %.2fs", exc, backoff)
                time.sleep(backoff)
                backoff = min(self._max_backoff_s, backoff * 2)
                try:
                    self._client = self._connect()
                except BusError:
                    continue
            except _RedisError as exc:
                raise BusError(f"redis op failed: {exc}") from exc

    # ------------------------------------------------------------------ pub/sub
    def publish(self, channel: str, payload: Any) -> int:
        """Publish ``payload`` (dict or BaseModel) as JSON on ``channel``."""
        body = _encode(payload)
        return int(self._with_reconnect(self._client.publish, channel, body))

    def psubscribe(self, pattern: str) -> Iterator[tuple[str, Any]]:
        """Yield (channel, decoded_payload) tuples for messages matching ``pattern``."""
        pubsub = self._client.pubsub()
        try:
            pubsub.psubscribe(pattern)
        except _RedisError as exc:
            raise BusError(f"psubscribe failed: {exc}") from exc
        try:
            for msg in pubsub.listen():
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") not in ("pmessage", "message"):
                    continue
                channel = msg.get("channel")
                if isinstance(channel, bytes):
                    channel = channel.decode("utf-8", errors="replace")
                yield (str(channel), _decode(msg.get("data")))
        finally:
            try:
                pubsub.punsubscribe(pattern)
                pubsub.close()
            except Exception:  # pragma: no cover - best-effort cleanup
                pass

    # ------------------------------------------------------------------ kv
    def get(self, key: str) -> Any:
        """GET ``key`` and JSON-decode the value, returning None when absent."""
        raw = self._with_reconnect(self._client.get, key)
        return _decode(raw)

    def set(self, key: str, value: Any, ex: int | None = None) -> bool:
        """SET ``key`` to JSON-encoded ``value``, optional expiry seconds ``ex``."""
        body = _encode(value)
        kwargs: dict[str, Any] = {}
        if ex is not None:
            kwargs["ex"] = int(ex)
        result = self._with_reconnect(self._client.set, key, body, **kwargs)
        return bool(result)

    # ------------------------------------------------------------------ locks
    def lock_ttl(self, key: str, ttl_s: int, *, token: str | None = None) -> str | None:
        """Acquire a single-holder lock via SET NX EX. Returns token or None."""
        token = token or uuid.uuid4().hex
        ok = self._with_reconnect(
            self._client.set, key, token, nx=True, ex=int(ttl_s)
        )
        return token if ok else None

    def unlock(self, key: str, token: str) -> bool:
        """Release a lock only if ``token`` matches the stored value (atomic)."""
        token_bytes = token.encode("utf-8")
        try:
            with self._client.pipeline() as pipe:
                pipe.watch(key)
                current = pipe.get(key)
                if current is None or current != token_bytes:
                    pipe.unwatch()
                    return False
                pipe.multi()
                pipe.delete(key)
                result = pipe.execute()
                return bool(result and int(result[0] or 0))
        except _RedisError as exc:
            raise BusError(f"unlock failed: {exc}") from exc

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        """Close the underlying Redis client connection pool."""
        try:
            self._client.close()
        except Exception:  # pragma: no cover - best effort
            pass
