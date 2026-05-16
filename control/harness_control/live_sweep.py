"""Live-sweep primitive (§20.4): forward dribble with online abort.

No offline IK. Stream `step_rad` deltas on a joint until one of:
- cumulative motion reaches `max_rad`
- safety envelope returns abort (via bridge.safety_verdict() if available)
- on_event(obs) returns True
"""

from __future__ import annotations

import time
from typing import Any, Callable

try:  # Spine.
    from harness_control.channels import EVT_LOG  # type: ignore
    from harness_control.errors import SafetyError  # type: ignore
except Exception:  # pragma: no cover
    EVT_LOG = "evt.log"

    class SafetyError(Exception):  # type: ignore[no-redef]
        """Local shim."""


def _publish(bus: Any, channel: str, payload: dict) -> None:
    """Best-effort publish through a bus-like object."""
    pub = getattr(bus, "publish", None)
    if callable(pub):
        try:
            pub(channel, payload)
            return
        except Exception:
            pass
    log = getattr(bus, "log", None)
    if callable(log):
        log({"event": channel, **payload})


def live_sweep(
    bus: Any,
    bridge: Any,
    joint: str,
    direction: int,
    max_rad: float,
    step_rad: float = 0.02,
    hz: float = 20.0,
    on_event: Callable[[Any], bool] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict:
    """Stream small deltas; halt on safety abort or on_event True.

    Args:
        bus: event bus (publishes EVT_LOG progress + abort events).
        bridge: motor bridge. Should expose `send_delta(joint, delta_rad)`
            and optionally `latest_obs()` / `safety_verdict(joint, delta)`.
        joint: joint name.
        direction: ±1.
        max_rad: cumulative magnitude cap.
        step_rad: per-tick delta magnitude.
        hz: tick rate.
        on_event: optional predicate of latest obs; returning True aborts.
        sleep_fn: injection for tests (defaults to time.sleep).

    Returns: dict with keys total_rad, ticks, reason.
    """
    if direction not in (-1, 1):
        raise SafetyError(f"live_sweep direction must be ±1, got {direction!r}")
    if step_rad <= 0:
        raise SafetyError("live_sweep step_rad must be > 0")
    if max_rad <= 0:
        raise SafetyError("live_sweep max_rad must be > 0")
    period = 1.0 / hz if hz > 0 else 0.0
    sleeper = sleep_fn if sleep_fn is not None else time.sleep
    total = 0.0
    ticks = 0
    reason = "max_reached"
    while total + step_rad <= max_rad + 1e-9:
        # Check safety before commanding.
        verdict = None
        sv = getattr(bridge, "safety_verdict", None)
        if callable(sv):
            try:
                verdict = sv(joint, direction * step_rad)
            except Exception:
                verdict = None
        if verdict is not None and getattr(verdict, "kind", "ok") == "abort":
            reason = f"safety_abort:{getattr(verdict, 'reason', '')}"
            _publish(bus, EVT_LOG, {
                "event": "live_sweep.abort",
                "joint": joint,
                "total_rad": total,
                "reason": reason,
            })
            break
        # Apply step.
        send = getattr(bridge, "send_delta", None)
        if callable(send):
            send(joint, direction * step_rad)
        total += step_rad
        ticks += 1
        # Post-step event predicate.
        if on_event is not None:
            obs_fn = getattr(bridge, "latest_obs", None)
            obs = obs_fn() if callable(obs_fn) else None
            try:
                done = bool(on_event(obs))
            except Exception:
                done = False
            if done:
                reason = "on_event"
                _publish(bus, EVT_LOG, {
                    "event": "live_sweep.on_event",
                    "joint": joint,
                    "total_rad": total,
                })
                break
        if period > 0 and total + step_rad <= max_rad + 1e-9:
            sleeper(period)
    _publish(bus, EVT_LOG, {
        "event": "live_sweep.done",
        "joint": joint,
        "direction": direction,
        "total_rad": total,
        "ticks": ticks,
        "reason": reason,
    })
    return {"total_rad": total, "ticks": ticks, "reason": reason}
