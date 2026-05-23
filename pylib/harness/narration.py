"""Small Redis-backed narration helper used by legacy skills."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from typing import Any

import redis


class Narration:
    """Emit human-readable runtime events without making skills depend on NAT."""

    def __init__(
        self,
        agent: str,
        *,
        trial_id: str | None = None,
        exp_id: str | None = None,
        trace_id: str | None = None,
        redis_url: str | None = None,
        **_: Any,
    ) -> None:
        self.agent = agent
        self.trial_id = trial_id
        self.exp_id = exp_id
        self.trace_id = trace_id
        self._redis_url = redis_url or os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")
        self._redis: redis.Redis | None = None

    def say(self, text: str, **data: Any) -> None:
        self._publish("narration.say", "info", text, data)

    def metric(self, name: str, value: float | int, **data: Any) -> None:
        payload = {"metric": name, "value": value, **data}
        self._publish("narration.metric", "info", f"{name}={value}", payload)

    def validate(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> tuple[bool, str]:
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            ok, reason = False, f"{type(exc).__name__}: {exc}"
        else:
            ok, reason = _normalize_validation(result)
        self._publish(
            "narration.validation",
            "info" if ok else "warn",
            "validation passed" if ok else "validation failed",
            {"validator": getattr(fn, "__name__", repr(fn)), "ok": ok, "reason": reason},
        )
        return ok, reason

    def bind(
        self,
        *,
        trial_id: str | None = None,
        exp_id: str | None = None,
        trace_id: str | None = None,
        **_: Any,
    ) -> "Narration":
        return Narration(
            self.agent,
            trial_id=trial_id if trial_id is not None else self.trial_id,
            exp_id=exp_id if exp_id is not None else self.exp_id,
            trace_id=trace_id if trace_id is not None else self.trace_id,
            redis_url=self._redis_url,
        )

    def start(self, text: str, **data: Any) -> None:
        self._publish("narration.start", "info", text, data)

    def progress(self, text: str, **data: Any) -> None:
        self._publish("narration.progress", "info", text, data)

    def succeed(self, text: str, **data: Any) -> None:
        self._publish("narration.succeed", "info", text, data)

    def fail(self, text: str, **data: Any) -> None:
        self._publish("narration.fail", "error", text, data)

    def remark(self, text: str, **data: Any) -> None:
        self.say(text, **data)

    def _publish(self, event: str, level: str, text: str, data: dict[str, Any]) -> None:
        entry = {
            "ts": time.time(),
            "tier": "low",
            "agent": self.agent,
            "event": event,
            "trial_id": self.trial_id,
            "exp_id": self.exp_id,
            "trace_id": self.trace_id,
            "data": {"level": level, "text": text, **data},
        }
        try:
            self._client().publish("evt.log", json.dumps(entry, separators=(",", ":"), default=str))
        except Exception:
            print(f"[{self.agent}] {event}: {text} {data}", flush=True)

    def _client(self) -> redis.Redis:
        if self._redis is None:
            self._redis = redis.Redis.from_url(self._redis_url, decode_responses=True)
        return self._redis


def _normalize_validation(result: Any) -> tuple[bool, str]:
    if isinstance(result, tuple) and result:
        return bool(result[0]), str(result[1] if len(result) > 1 else "ok")
    if isinstance(result, bool):
        return result, "ok" if result else "failed"
    return bool(result), "ok" if result else "failed"
