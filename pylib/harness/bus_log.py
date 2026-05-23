"""harness.bus_log — unified JSON logger + Redis evt.log emitter.

Goal: every print / warn / status update from every skill becomes (a) a JSON
line on the skill's own stdout (which lands in
state/logs/stack/continuous-<skill>.log so operators can tail it), and (b) a
publish on `evt.log` so the narrator skill picks it up and turns it into a
casual one-line spoken update via /brain/tts.

This replaces the ad-hoc `def _log(event, **fields): ...` block that every
skill duplicates today.

## Usage

```python
from harness.bus_log import get_logger

log = get_logger("base_explore")          # one per skill/module
log.info("heartbeat", mode="off")
log.warn("redis_unreachable", host="127.0.0.1:6379")
log.error("rclpy_init_failed", error=str(exc))

# Or trace function entry/exit:
@log.trace
def _set_mode(payload, why):
    ...
```

## What narrator sees

Every log call publishes `evt.log` with this shape:

    {"ts": 1779149646.4, "tier": "low", "agent": "<skill>",
     "event": "<event_name>", "level": "info|warn|error", "data": {...}}

narrator's existing filter drops `event in {health.tick, bt.tick,
narration.metric}` and `agent == narrator` so we don't infinitely loop. Heavy
high-rate events (e.g. per-tick heartbeats) should keep their existing event
name `heartbeat` and add `level="info"` — narrator will still receive them
but its 4s cooldown plus narrator-side dedup keeps the spoken output quiet
unless the content actually changed.

## Why best-effort Redis publish

We never want logging to block the caller. If Redis is down, the JSON still
hits stdout (so the file log is intact) and the publish silently fails. A
background thread retries the Redis connection every 5s.
"""
from __future__ import annotations

import json
import logging as _stdlib_logging
import os
import sys
import threading
import time
import traceback
from functools import wraps
from typing import Any, Callable, TypeVar

_REDIS_URL = os.environ.get(
    "HARNESS_REDIS_URL", os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
)
_LOG_CHANNEL = os.environ.get("HARNESS_LOG_CHANNEL", "evt.log")
_TIER = os.environ.get("HARNESS_LOG_TIER", "low")

_RECONNECT_S = 5.0
_redis_lock = threading.Lock()
_redis_handle: Any = None
_last_connect_fail: float = 0.0


def _get_redis():
    """Lazy + cached redis connection. None when redis is unreachable."""
    global _redis_handle, _last_connect_fail
    with _redis_lock:
        if _redis_handle is not None:
            return _redis_handle
        now = time.monotonic()
        if now - _last_connect_fail < _RECONNECT_S:
            return None
        try:
            import redis  # type: ignore
            r = redis.from_url(_REDIS_URL, socket_connect_timeout=1.0,
                               socket_timeout=1.0)
            r.ping()
            _redis_handle = r
            return r
        except Exception:
            _last_connect_fail = now
            return None


def _drop_redis():
    global _redis_handle, _last_connect_fail
    with _redis_lock:
        _redis_handle = None
        _last_connect_fail = time.monotonic()


F = TypeVar("F", bound=Callable[..., Any])


class BusLogger:
    """Per-skill JSON logger. Cheap to instantiate; safe across threads."""

    __slots__ = ("agent",)

    def __init__(self, agent: str) -> None:
        self.agent = agent

    # ---- core emit -------------------------------------------------------

    def _emit(self, event: str, level: str, **fields: Any) -> None:
        rec = {
            "ts": time.time(),
            "tier": _TIER,
            "agent": self.agent,
            "event": event,
            "level": level,
            "data": fields,
        }
        line = json.dumps(rec, default=str)
        try:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
        except Exception:
            pass
        r = _get_redis()
        if r is not None:
            try:
                r.publish(_LOG_CHANNEL, line)
            except Exception:
                _drop_redis()

    # ---- public API ------------------------------------------------------

    def info(self, event: str, **fields: Any) -> None:
        self._emit(event, "info", **fields)

    def warn(self, event: str, **fields: Any) -> None:
        self._emit(event, "warn", **fields)

    def error(self, event: str, **fields: Any) -> None:
        self._emit(event, "error", **fields)

    def trace(self, func: F) -> F:
        """Decorator: emit function_entered / function_exited / function_raised."""
        name = func.__name__

        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any):
            self._emit(f"{name}.enter", "info", func=name)
            try:
                result = func(*args, **kwargs)
            except Exception as exc:
                self._emit(f"{name}.raised", "error",
                           func=name, error=str(exc),
                           tb=traceback.format_exc(limit=2))
                raise
            self._emit(f"{name}.exit", "info", func=name)
            return result

        return wrapper  # type: ignore[return-value]


_loggers: dict[str, BusLogger] = {}
_loggers_lock = threading.Lock()


def get_logger(agent: str) -> BusLogger:
    """Return a process-wide singleton BusLogger for the given agent name."""
    with _loggers_lock:
        lg = _loggers.get(agent)
        if lg is None:
            lg = BusLogger(agent)
            _loggers[agent] = lg
        return lg


# ── stdlib logging bridge ────────────────────────────────────────────────────
#
# For modules that already use Python's `logging` module (most rclpy nodes,
# many cloud-side packages), install a handler that forwards every record to
# evt.log so narrator picks them up alongside skill events. Opt-in to avoid
# clobbering existing handler configuration:
#
#     from harness.bus_log import install_logging_bridge
#     install_logging_bridge("perception_bridge")
#
# Idempotent. Records of level WARNING or higher are emitted; everything else
# is dropped (use the explicit BusLogger.info for routine status).


class _StdlibBridge(_stdlib_logging.Handler):
    def __init__(self, agent: str) -> None:
        super().__init__(level=_stdlib_logging.WARNING)
        self._log = get_logger(agent)

    def emit(self, record: _stdlib_logging.LogRecord) -> None:
        level = "error" if record.levelno >= _stdlib_logging.ERROR else "warn"
        self._log._emit(
            f"{record.name}.{record.levelname.lower()}",
            level,
            msg=record.getMessage(),
            module=record.module,
            line=record.lineno,
        )


_bridge_installed: dict[str, bool] = {}


def install_logging_bridge(agent: str, logger_name: str = "") -> None:
    """Attach a BusLogger handler to the named stdlib logger (default: root)."""
    key = f"{agent}:{logger_name}"
    if _bridge_installed.get(key):
        return
    handler = _StdlibBridge(agent)
    _stdlib_logging.getLogger(logger_name).addHandler(handler)
    _bridge_installed[key] = True
