"""Narration — stream progress + metrics from a skill or agent.

A `Narration` instance is the standard way for a skill/agent function to
say what it is doing right now, what numeric metric just changed, and
whether a validation step passed. Output goes to three places:

  1. Redis pub/sub on `swarm.narration.text` (free-form lines) and
     `swarm.narration.numeric` (named metrics). `log-stream` is already
     subscribed to `swarm.narration.*` and writes them to the trial dir's
     `narration.jsonl`.
  2. `evt.log` — same payload plus the canonical tier/agent/event/ts
     envelope so the orchestrator's filters can find narration events.
  3. stderr — a one-line human-readable echo (timestamp, source, text)
     so an interactive `python3 skill.py …` invocation shows progress
     even when Redis is down.

Design notes:
  - Construction never raises. If Redis is unreachable we transparently
    fall back to stderr-only; callers do not need to wrap calls in
    try/except.
  - The class is intentionally thread-safe-by-not-sharing-state: each
    method serializes JSON locally and calls `redis.publish` directly.
    `redis-py` clients are thread-safe for publish.
  - `step()` is a context manager that emits a "begin" line, times the
    body, emits "ok" / "fail" with elapsed seconds, and re-raises on
    error. This is the recommended way to wrap a logical phase of work.
  - `validate()` runs a validator function (see `harness.validators`),
    narrates the `(ok, reason)` result, and returns the tuple so the
    caller can branch on it.

Typical use at the top of a skill or agent:

    from harness.narration import Narration
    nar = Narration("low-executor", trial_id=trial_id)
    nar.say("amend received", trace_id=trace_id)
    ok, why = nar.validate(validators.required_fields, payload, ["op", "id"])
    if not ok: ...
    with nar.step("publish_applied"):
        r.publish("ctl.plan.applied", json_payload)
    nar.metric("amend_latency_ms", (time.time() - t0) * 1000.0)
"""

from __future__ import annotations

import json
import os
import sys
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Mapping, Optional, Tuple

# We never want narration construction to bring down a skill. Importing
# redis is deferred to first use so the module loads cleanly in
# environments without the dep (e.g. the test-cycle's docstring linter).
_REDIS = None


def _redis_client(url: Optional[str]):
    global _REDIS
    if _REDIS is not None:
        return _REDIS
    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        return None
    redis_url = url or os.environ.get(
        "HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0"
    )
    try:
        client = redis.Redis.from_url(redis_url, decode_responses=True,
                                       socket_connect_timeout=0.25)
        # We do not ping here — publish is fire-and-forget; the caller is
        # tolerant of bus-down. Caching the client is fine.
        _REDIS = client
        return client
    except Exception:
        return None


def _ts() -> float:
    return time.time()


class Narration:
    """Streams text + numeric progress from one skill/agent invocation.

    Success of any narrated call is defined as "the JSON envelope was
    constructed without raising"; the publish itself is best-effort. We
    do not retry or buffer — if Redis is down, the stderr echo is the
    only record, and that is by design (we never want narration to slow
    the hot path).
    """

    TEXT_CHANNEL = "swarm.narration.text"
    NUMERIC_CHANNEL = "swarm.narration.numeric"
    EVT_LOG_CHANNEL = "evt.log"

    def __init__(
        self,
        source: str,
        *,
        tier: Optional[str] = None,
        trial_id: Optional[str] = None,
        exp_id: Optional[str] = None,
        trace_id: Optional[str] = None,
        redis_url: Optional[str] = None,
        echo: bool = True,
        echo_stream=sys.stderr,
    ) -> None:
        self.source = source
        self.tier = tier or _guess_tier(source)
        self.trial_id = trial_id
        self.exp_id = exp_id
        self.trace_id = trace_id
        self.redis = _redis_client(redis_url)
        self.echo = echo
        self.echo_stream = echo_stream

    # ---------- core publishes ----------

    def say(self, text: str, **fields: Any) -> None:
        """Free-form line. Fields are merged into the payload."""
        payload = {
            "from": self.source,
            "text": text,
            "ts": _ts(),
            **self._envelope_fields(),
            **fields,
        }
        self._publish(self.TEXT_CHANNEL, payload)
        self._mirror_to_evt_log("narration", text=text, extra=fields)
        if self.echo:
            self._echo_text(text, fields)

    def metric(self, name: str, value: float, **fields: Any) -> None:
        """One named numeric reading (latency, score, count, …)."""
        try:
            v = float(value)
        except (TypeError, ValueError):
            self.say(f"metric:{name} non-numeric value={value!r}")
            return
        payload = {
            "from": self.source,
            "channel": name,
            "value": v,
            "ts": _ts(),
            **self._envelope_fields(),
            **fields,
        }
        self._publish(self.NUMERIC_CHANNEL, payload)
        self._mirror_to_evt_log("metric", text=f"{name}={v}",
                                extra={"name": name, "value": v, **fields})
        if self.echo:
            self._echo_text(f"metric {name}={v:g}", fields)

    # ---------- structured helpers ----------

    @contextmanager
    def step(self, name: str, **fields: Any) -> Iterator["Narration"]:
        """Bracket a logical phase. Emits begin / ok / fail with elapsed_s.

        Success: body completes without raising → `ok` narration carries
        `elapsed_s` metric.
        Failure: body raises → `fail` narration carries `elapsed_s` and
        `error` (exception class + str); exception re-raises.
        """
        t0 = _ts()
        self.say(f"step.begin {name}", **fields)
        try:
            yield self
        except BaseException as exc:
            dt = _ts() - t0
            self.metric(f"{name}.elapsed_s", dt)
            self.say(
                f"step.fail {name}",
                error=f"{type(exc).__name__}: {exc}",
                elapsed_s=round(dt, 6),
                **fields,
            )
            raise
        else:
            dt = _ts() - t0
            self.metric(f"{name}.elapsed_s", dt)
            self.say(f"step.ok {name}", elapsed_s=round(dt, 6), **fields)

    def validate(
        self,
        fn: Callable[..., Tuple[bool, str]],
        *args: Any,
        **kwargs: Any,
    ) -> Tuple[bool, str]:
        """Run a `(ok, reason)`-returning validator and narrate the verdict.

        The validator's `__name__` shows up in the narration so the
        agent reading the trace can grep for which check failed.
        """
        name = getattr(fn, "__name__", "validator")
        try:
            ok, reason = fn(*args, **kwargs)
        except Exception as exc:  # pragma: no cover — defensive
            self.say(f"validate.{name} raised", error=f"{type(exc).__name__}: {exc}")
            return False, f"{type(exc).__name__}: {exc}"
        verdict = "ok" if ok else "fail"
        self.say(f"validate.{name} {verdict}", reason=reason)
        self.metric(f"validate.{name}", 1.0 if ok else 0.0, reason=reason)
        return ok, reason

    # ---------- bind / rebind context ----------

    def bind(self, **fields: Any) -> "Narration":
        """Return a child narrator that inherits config and overlays fields.

        Use when entering a per-trial / per-trace block so subsequent
        say/metric calls automatically carry the right identifiers.
        """
        child = Narration(
            self.source,
            tier=self.tier,
            trial_id=fields.get("trial_id", self.trial_id),
            exp_id=fields.get("exp_id", self.exp_id),
            trace_id=fields.get("trace_id", self.trace_id),
            echo=self.echo,
            echo_stream=self.echo_stream,
        )
        child.redis = self.redis  # share the cached client
        return child

    # ---------- internals ----------

    def _envelope_fields(self) -> Mapping[str, Any]:
        out: dict = {}
        if self.trial_id is not None:
            out["trial_id"] = self.trial_id
        if self.exp_id is not None:
            out["exp_id"] = self.exp_id
        if self.trace_id is not None:
            out["trace_id"] = self.trace_id
        return out

    def _publish(self, channel: str, payload: dict) -> None:
        if self.redis is None:
            return
        try:
            self.redis.publish(channel, json.dumps(payload, separators=(",", ":")))
        except Exception:
            # Bus blip; we already echoed to stderr. Drop the client so
            # the next call re-resolves the URL (Redis may have come back).
            global _REDIS
            _REDIS = None
            self.redis = None

    def _mirror_to_evt_log(
        self,
        kind: str,
        *,
        text: str,
        extra: Mapping[str, Any],
    ) -> None:
        if self.redis is None:
            return
        entry = {
            "ts": _ts(),
            "tier": self.tier,
            "agent": self.source,
            "event": f"narration.{kind}",
            "trial_id": self.trial_id,
            "exp_id": self.exp_id,
            "trace_id": self.trace_id,
            "data": {"text": text, **dict(extra)},
        }
        try:
            self.redis.publish(self.EVT_LOG_CHANNEL,
                               json.dumps(entry, separators=(",", ":")))
        except Exception:
            pass

    def _echo_text(self, text: str, fields: Mapping[str, Any]) -> None:
        try:
            tag = self.source
            tid = self.trial_id or "-"
            extra = ""
            if fields:
                extra = " " + " ".join(
                    f"{k}={v}" for k, v in fields.items()
                    if k not in ("trial_id", "exp_id", "trace_id")
                )
            print(f"[{tag} trial={tid}] {text}{extra}",
                  file=self.echo_stream, flush=True)
        except Exception:
            pass


def _guess_tier(source: str) -> str:
    """Best-effort tier inference from the conventional name prefix."""
    s = source.lower()
    if s.startswith("low-"):
        return "low"
    if s.startswith("mid-"):
        return "mid"
    if s.startswith("high-"):
        return "high"
    return "low"
