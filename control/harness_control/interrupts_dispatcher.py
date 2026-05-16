"""Interrupt Dispatcher (§35).

Implements:
- 10-level priority queue (lower number = higher priority).
- Idempotent dedup by `Interrupt.id`; within 100 ms, coalesce by
  `cause_hash` and upgrade level if higher.
- Exit-mode state machine: H / R / S / A.
- Deceleration profile target generators (brake_max, smooth_50ms,
  decel_200ms, retreat).
- Atomic-segment honoring: levels >= 3 buffer to segment boundary; 0-2
  preempt instantly.
- Per-trial budget: §35.9 caps.
"""

from __future__ import annotations

import hashlib
import heapq
import math
import os
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable

try:  # Spine.
    from harness_control.schemas import Interrupt, InterruptLevel  # type: ignore
    from harness_control.contracts import InterruptDispatcher  # type: ignore
    from harness_control.channels import (  # type: ignore
        INTERRUPT_FIRED,
        INTERRUPT_PROGRESSED,
        INTERRUPT_RESOLVED,
        EVT_LOG,
    )
    from harness_control.errors import InterruptError  # type: ignore
    from harness_control.ids import new_interrupt_id  # type: ignore
except Exception:  # pragma: no cover

    class InterruptLevel(IntEnum):  # type: ignore[no-redef]
        """Local shim of the Spine InterruptLevel enum (§35.1)."""

        HARDWARE = 0
        SAFETY = 1
        PEER_ABORT = 2
        USER_ABORT = 3
        SYSTEM_FAULT = 4
        TASK_FAILURE = 5
        TASK_SUCCESS = 6
        USER_DIRECTIVE = 7
        PEER_TURN = 8
        PLAN_AMENDMENT = 9

    @dataclass
    class Interrupt:  # type: ignore[no-redef]
        """Local shim of the Spine Interrupt dataclass."""

        level: int = 0
        source: str = ""
        cause: str = ""
        cause_hash: str | None = None
        id: str = ""
        decel_profile: str | None = None
        exit_mode: str | None = None
        state: dict = field(default_factory=dict)
        recovery: dict | None = None

    class InterruptDispatcher:  # type: ignore[no-redef]
        """Local shim Protocol."""

        def fire(self, interrupt: Interrupt) -> None:  # noqa: D401
            """Submit an interrupt."""
            raise NotImplementedError

    INTERRUPT_FIRED = "evt.interrupt.fired"
    INTERRUPT_PROGRESSED = "evt.interrupt.progressed"
    INTERRUPT_RESOLVED = "evt.interrupt.resolved"
    EVT_LOG = "evt.log"

    class InterruptError(Exception):  # type: ignore[no-redef]
        """Local shim."""

    _counter = [0]

    def new_interrupt_id() -> str:  # type: ignore[no-redef]
        """Local monotonic-ish id."""
        _counter[0] += 1
        return f"int-{int(time.time() * 1000)}-{_counter[0]:06d}"


# Exit-mode -> profile defaults (§35.1). Values are Spine DecelProfile literals.
_DEFAULT_PROFILE_FOR_LEVEL: dict[int, str] = {
    0: "max_torque_brake",
    1: "smooth_50ms",
    2: "smooth_50ms",
    3: "decel_200ms",
    4: "retreat_to_safe",
    5: "retreat_to_safe",
    6: "settle_chunk",
    7: "settle_chunk",
    8: "settle_chunk",
    9: "no_decel",
}

_DEFAULT_EXIT_FOR_LEVEL: dict[int, str] = {
    0: "H",
    1: "H",  # may be R; user can override per-interrupt
    2: "H",
    3: "H",
    4: "R",
    5: "R",
    6: "S",
    7: "S",
    8: "A",
    9: "A",
}

# §35.9 per-trial budget caps.
_DEFAULT_BUDGET: dict[int, int] = {
    1: 3,  # envelope
    2: 3,  # peer
    4: 2,  # system fault
    9: 6,  # plan amendments
}

# §35.4 atomic segment threshold (levels >= this queue to boundary).
_ATOMIC_QUEUE_THRESHOLD: int = 3

# §35.7 cause-hash coalesce window (s).
_DEDUP_WINDOW_S: float = 0.100


def _hash_cause(cause: str) -> str:
    """Stable SHA1 hash for a cause string."""
    return "sha1:" + hashlib.sha1(cause.encode("utf-8")).hexdigest()


# ---------- Deceleration profile generators (§35.3) ---------------------

# Friendly aliases for decel_target() callers; map to canonical profile keys.
_PROFILE_ALIASES: dict[str, str] = {
    "brake_max": "max_torque_brake",
    "retreat": "retreat_to_safe",
    "settle": "settle_chunk",
    "none": "no_decel",
}


def decel_target(
    profile: str,
    q_now: list[float],
    qd_now: list[float],
    t_ms_since_trigger: float,
    j_max_decel: float = 12.0,
    retreat_traj: Callable[[float], list[float]] | None = None,
) -> list[float]:
    """Compute the deceleration target for the given profile."""
    p = _PROFILE_ALIASES.get(profile, profile)
    if p == "max_torque_brake":
        # Clamp to zero velocity using max decel; simple kinematic step.
        out: list[float] = []
        for q, qd in zip(q_now, qd_now):
            sign = 1.0 if qd >= 0 else -1.0
            # Distance to zero velocity at j_max_decel:
            d = (qd * qd) / (2.0 * j_max_decel) if j_max_decel > 0 else 0.0
            out.append(q + sign * d)
        return out
    if p == "smooth_50ms":
        return _cubic_ease_to_zero(q_now, qd_now, duration_ms=50.0, t_ms=t_ms_since_trigger)
    if p == "decel_200ms":
        return _cubic_ease_to_zero(q_now, qd_now, duration_ms=200.0, t_ms=t_ms_since_trigger)
    if p == "retreat_to_safe":
        if retreat_traj is not None:
            return list(retreat_traj(t_ms_since_trigger))
        # Default: hold pose (no precomputed retreat).
        return list(q_now)
    if p == "settle_chunk":
        # Drift to zero velocity over 500 ms (end of chunk horizon).
        return _cubic_ease_to_zero(q_now, qd_now, duration_ms=500.0, t_ms=t_ms_since_trigger)
    if p == "no_decel":
        return list(q_now)
    raise InterruptError(f"unknown decel profile: {profile!r}")


def _cubic_ease_to_zero(
    q_now: list[float],
    qd_now: list[float],
    duration_ms: float,
    t_ms: float,
) -> list[float]:
    """Cubic ease-out from current velocity to zero over duration_ms."""
    if duration_ms <= 0:
        return list(q_now)
    s = max(0.0, min(1.0, t_ms / duration_ms))
    # Position offset under cubic ease-out: ∫ qd(1 - 3s² + 2s³) ds.
    factor = s - s * s * s + 0.5 * s * s  # smooth approximate integral term
    # Scale by duration in seconds to get a position offset.
    dt_s = duration_ms / 1000.0
    return [q + qd * dt_s * (1.0 - factor) for q, qd in zip(q_now, qd_now)]


# ---------- Dispatcher ---------------------------------------------------


@dataclass(order=True)
class _QueueItem:
    """Heap entry: (level, fifo_seq, interrupt)."""

    level: int
    seq: int
    interrupt: Interrupt = field(compare=False)


@dataclass
class _Budget:
    """Per-trial counters keyed by cause-level."""

    counts: dict[int, int] = field(default_factory=dict)
    exceeded: dict[int, bool] = field(default_factory=dict)


class Dispatcher(InterruptDispatcher):
    """In-process implementation of §35's interrupt state machine."""

    def __init__(
        self,
        bus: Any | None = None,
        budget_caps: dict[int, int] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """Construct a Dispatcher bound to an optional event bus."""
        self.bus = bus
        self.budget_caps: dict[int, int] = dict(budget_caps or _DEFAULT_BUDGET)
        self._clock: Callable[[], float] = clock or time.time
        self._heap: list[_QueueItem] = []
        self._fifo: int = 0
        self._seen_ids: set[str] = set()
        self._recent_causes: dict[str, tuple[float, str, int]] = {}
        # cause_hash -> (ts, interrupt.id, level)
        self._sources: dict[str, Callable[..., Any]] = {}
        self._subs: list[tuple[int, Callable[[Interrupt], None]]] = []
        self._budget: _Budget = _Budget()
        self._in_atomic: bool = False
        self._atomic_id: str | None = None
        self._mode: str | None = None  # H | R | S | A | None
        self._active: Interrupt | None = None
        self._trigger_ts: float = 0.0
        self.history: list[Interrupt] = []

    # -- registration ----------------------------------------------------

    def register_source(self, name: str, source: Callable[..., Any]) -> None:
        """Register a named source callable (for inspection/debug)."""
        self._sources[name] = source

    def subscribe(self, level_min: int, callback: Callable[[Interrupt], None]) -> None:
        """Subscribe a callback to interrupts at or above `level_min` priority.

        Note: "above priority" means *numerically <=* level_min, since lower
        numbers are higher priority. We use ≤ here per §35.11 convention.
        """
        self._subs.append((int(level_min), callback))

    # -- atomic segment hints --------------------------------------------

    def enter_atomic(self, segment_id: str) -> None:
        """Mark an atomic segment begin; levels >= 3 will queue (§35.4)."""
        self._in_atomic = True
        self._atomic_id = segment_id

    def exit_atomic(self) -> None:
        """End the atomic segment; drain queued interrupts."""
        self._in_atomic = False
        self._atomic_id = None
        # Drain anything that was queued waiting on the boundary.
        self._drain()

    # -- public API ------------------------------------------------------

    def fire(self, interrupt: Interrupt) -> str | None:
        """Submit an interrupt. Returns its id, or None if deduped/refused."""
        if not getattr(interrupt, "id", ""):
            interrupt.id = new_interrupt_id()
        if not getattr(interrupt, "cause_hash", None):
            interrupt.cause_hash = _hash_cause(getattr(interrupt, "cause", ""))
        if not getattr(interrupt, "decel_profile", None):
            interrupt.decel_profile = _DEFAULT_PROFILE_FOR_LEVEL.get(
                int(interrupt.level), "smooth_50ms"
            )
        if not getattr(interrupt, "exit_mode", None):
            interrupt.exit_mode = _DEFAULT_EXIT_FOR_LEVEL.get(int(interrupt.level), "H")
        # §35.7 exact-id dedup.
        if interrupt.id in self._seen_ids:
            return None
        # §35.7 cause-hash coalesce within 100 ms.
        now = self._clock()
        prev = self._recent_causes.get(interrupt.cause_hash)
        if prev is not None and (now - prev[0]) <= _DEDUP_WINDOW_S:
            prev_ts, prev_id, prev_lvl = prev
            new_lvl = int(interrupt.level)
            if new_lvl < prev_lvl:
                # Upgrade priority of the already-handled cause: re-queue with
                # higher priority (lower number wins).
                self._recent_causes[interrupt.cause_hash] = (now, prev_id, new_lvl)
                self._publish(EVT_LOG, {
                    "event": "interrupt.upgraded",
                    "id": prev_id,
                    "from_level": prev_lvl,
                    "to_level": new_lvl,
                })
                interrupt.id = prev_id  # keep the original id
                self._seen_ids.add(interrupt.id)
                self._record_and_enqueue(interrupt, upgraded=True)
                return prev_id
            # Same/lower priority duplicate within window: drop.
            return None
        # §35.9 budget cap.
        cap = self.budget_caps.get(int(interrupt.level))
        if cap is not None:
            cur = self._budget.counts.get(int(interrupt.level), 0)
            if cur >= cap and not self._budget.exceeded.get(int(interrupt.level), False):
                self._budget.exceeded[int(interrupt.level)] = True
                self._publish(EVT_LOG, {
                    "event": "interrupt.budget_exhausted",
                    "level": int(interrupt.level),
                    "cap": cap,
                    "trial_outcome_impact": "failure_unstable",
                })
                # Auto-fail trial event; still queue the offending interrupt.
        self._seen_ids.add(interrupt.id)
        self._recent_causes[interrupt.cause_hash] = (now, interrupt.id, int(interrupt.level))
        self._budget.counts[int(interrupt.level)] = (
            self._budget.counts.get(int(interrupt.level), 0) + 1
        )
        self._record_and_enqueue(interrupt)
        return interrupt.id

    def step(self) -> Interrupt | None:
        """Pop and handle one interrupt (used by tests / reflexive loop)."""
        return self._drain_one()

    def drain(self) -> list[Interrupt]:
        """Pop and handle everything currently dispatchable."""
        out: list[Interrupt] = []
        while True:
            it = self._drain_one()
            if it is None:
                break
            out.append(it)
        return out

    def reset_budget(self) -> None:
        """Clear per-trial counters; called between trials."""
        self._budget = _Budget()
        self._seen_ids.clear()
        self._recent_causes.clear()

    # -- resume policy (§35.8) -------------------------------------------

    def request_resume(self, directive: str, context: dict | None = None) -> bool:
        """Resume requires an explicit directive (§35.8). Returns True if accepted."""
        if directive not in ("continue", "retry", "abort_trial"):
            self._publish(EVT_LOG, {
                "event": "resume_refused",
                "reasons": ["unknown_directive"],
                "directive": directive,
            })
            return False
        if self._mode != "H":
            self._publish(EVT_LOG, {
                "event": "resume_refused",
                "reasons": ["not_in_mode_H"],
                "mode": self._mode,
            })
            return False
        self._mode = None
        self._active = None
        self._publish(EVT_LOG, {"event": "resumed", "directive": directive})
        return True

    # -- internals -------------------------------------------------------

    def _record_and_enqueue(self, interrupt: Interrupt, upgraded: bool = False) -> None:
        """Push to heap, publish FIRED, and (maybe) dispatch immediately."""
        self.history.append(interrupt)
        if not upgraded:
            self._publish(INTERRUPT_FIRED, {
                "event": "interrupt.fired",
                "id": interrupt.id,
                "level": int(interrupt.level),
                "source": interrupt.source,
                "cause": interrupt.cause,
                "cause_hash": interrupt.cause_hash,
                "exit_mode": interrupt.exit_mode,
                "decel_profile": interrupt.decel_profile,
            })
        self._fifo += 1
        heapq.heappush(self._heap, _QueueItem(
            level=int(interrupt.level),
            seq=self._fifo,
            interrupt=interrupt,
        ))
        # Levels 0–2 preempt instantly, even mid-atomic (§35.4).
        if int(interrupt.level) <= 2 or not self._in_atomic:
            # If we're in atomic and the level is >= threshold, hold.
            if self._in_atomic and int(interrupt.level) >= _ATOMIC_QUEUE_THRESHOLD:
                return
            self._drain_one()

    def _drain(self) -> None:
        """Drain everything currently allowed to run."""
        while True:
            if not self._heap:
                return
            top = self._heap[0]
            if self._in_atomic and top.level >= _ATOMIC_QUEUE_THRESHOLD:
                return
            self._drain_one()

    def _drain_one(self) -> Interrupt | None:
        """Pop the highest-priority dispatchable interrupt; run handlers."""
        if not self._heap:
            return None
        top = self._heap[0]
        if self._in_atomic and top.level >= _ATOMIC_QUEUE_THRESHOLD:
            return None
        item = heapq.heappop(self._heap)
        it = item.interrupt
        self._active = it
        self._mode = it.exit_mode
        self._trigger_ts = self._clock()
        # Fan out to subscribers (callback receives the Interrupt).
        for level_min, cb in self._subs:
            if int(it.level) <= level_min:
                try:
                    cb(it)
                except Exception as exc:  # subscribers must not crash dispatcher
                    self._publish(EVT_LOG, {
                        "event": "interrupt.subscriber_error",
                        "id": it.id,
                        "error": str(exc),
                    })
        self._publish(INTERRUPT_PROGRESSED, {
            "event": "interrupt.progressed",
            "id": it.id,
            "phase": "decel_started",
        })
        # We don't run motion here; the reflexive loop owns that. Mark
        # resolved for terminal modes that don't need follow-up motion.
        if it.exit_mode in ("A", "S"):
            self._mark_resolved(it, successor="IDLE")
        # Mode H stays active until request_resume.
        return it

    def _mark_resolved(self, it: Interrupt, successor: str) -> None:
        """Emit RESOLVED for an interrupt; clear active state."""
        self._publish(INTERRUPT_RESOLVED, {
            "event": "interrupt.resolved",
            "id": it.id,
            "successor_state": successor,
        })
        self._active = None
        if it.exit_mode != "H":
            self._mode = None

    def _publish(self, channel: str, payload: dict) -> None:
        """Best-effort bus publish."""
        if self.bus is None:
            return
        pub = getattr(self.bus, "publish", None)
        if callable(pub):
            try:
                pub(channel, payload)
                return
            except Exception:
                pass
        log = getattr(self.bus, "log", None)
        if callable(log):
            log({"event": channel, **payload})

    # -- introspection ---------------------------------------------------

    @property
    def mode(self) -> str | None:
        """Currently active exit mode, if any."""
        return self._mode

    @property
    def active(self) -> Interrupt | None:
        """The currently-active interrupt (if not yet resolved)."""
        return self._active

    @property
    def queue_size(self) -> int:
        """Number of pending interrupts in the priority queue."""
        return len(self._heap)
