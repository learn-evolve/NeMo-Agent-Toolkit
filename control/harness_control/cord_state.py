"""Cord-state estimator (§20.3).

Integrates base yaw deltas, fires CORD_WARN/CORD_ABORT/CORD_RESET via the
provided Bus. Confidence decays with time-since-calibration. The wire-format
`CordState` schema only carries `state`, `wrap_rad`, `base_yaw_rad`, and
`last_reset_t`; confidence and other bookkeeping are kept private to the
tracker.
"""

from __future__ import annotations

import math
import os
import time
from typing import Any

try:  # Spine — may not exist in this worktree.
    from harness_control.schemas import CordState  # type: ignore
    from harness_control.channels import CORD_WARN, CORD_ABORT, CORD_RESET  # type: ignore
    from harness_control.config import settings  # type: ignore
except Exception:  # pragma: no cover — local fallbacks.
    from dataclasses import dataclass

    @dataclass
    class CordState:  # type: ignore[no-redef]
        """Local shim of the Spine CordState dataclass."""

        state: str = "ok"
        wrap_rad: float = 0.0
        base_yaw_rad: float | None = None
        last_reset_t: float | None = None

    CORD_WARN = "evt.cord.warn"
    CORD_ABORT = "evt.cord.abort"
    CORD_RESET = "evt.cord.reset"

    class _Settings:
        cord_warn_rad: float = float(os.environ.get("HARNESS_CORD_WRAP_WARN_RAD", 4 * math.pi))
        cord_abort_rad: float = float(os.environ.get("HARNESS_CORD_WRAP_ABORT_RAD", 8 * math.pi))

    settings = _Settings()  # type: ignore[assignment]


# Confidence half-life (s). After this, confidence ≈ 0.5.
_CONF_HALF_LIFE_S: float = 600.0


class CordTracker:
    """Integrate base yaw deltas; fire warn/abort events through a Bus."""

    def __init__(
        self,
        bus: Any,
        warn_rad: float | None = None,
        abort_rad: float | None = None,
        clock: Any = None,
    ) -> None:
        """Create a tracker bound to a Bus with publish(channel, payload)."""
        self.bus = bus
        self.warn_rad: float = float(
            warn_rad if warn_rad is not None else getattr(settings, "cord_warn_rad", 4 * math.pi)
        )
        self.abort_rad: float = float(
            abort_rad if abort_rad is not None else getattr(settings, "cord_abort_rad", 8 * math.pi)
        )
        self._clock = clock or time.time
        # Private bookkeeping not carried in the wire-format CordState schema.
        self._wrap_rad: float = 0.0
        self._last_reset_t: float = self._clock()
        self._confidence: float = 1.0
        self._warn_fired: bool = False
        self._abort_fired: bool = False

    # -- public -----------------------------------------------------------

    @property
    def wrap_rad(self) -> float:
        """Signed cumulative base yaw since the last reset."""
        return self._wrap_rad

    @property
    def confidence(self) -> float:
        """Confidence in the current wrap estimate (decays with time)."""
        dt = max(0.0, self._clock() - self._last_reset_t)
        # Exponential decay: c(t) = 0.5 ** (dt / half_life).
        self._confidence = 0.5 ** (dt / _CONF_HALF_LIFE_S)
        return self._confidence

    @property
    def state(self) -> CordState:
        """Build a CordState snapshot from current private bookkeeping."""
        return self._snapshot()

    def update(self, yaw_delta_rad: float) -> CordState:
        """Add a yaw delta (rad), evaluate thresholds, possibly publish."""
        self._wrap_rad += float(yaw_delta_rad)
        mag = abs(self._wrap_rad)
        # Refresh confidence on every update so callers see fresh value.
        _ = self.confidence
        if mag >= self.abort_rad and not self._abort_fired:
            self._abort_fired = True
            self._publish(CORD_ABORT, {
                "wrap_rad": self._wrap_rad,
                "threshold_rad": self.abort_rad,
                "ts": self._clock(),
            })
        elif mag >= self.warn_rad and not self._warn_fired:
            self._warn_fired = True
            self._publish(CORD_WARN, {
                "wrap_rad": self._wrap_rad,
                "threshold_rad": self.warn_rad,
                "ts": self._clock(),
            })
        return self._snapshot()

    def reset(self) -> None:
        """Zero the wrap estimate and publish CORD_RESET."""
        self._wrap_rad = 0.0
        self._last_reset_t = self._clock()
        self._confidence = 1.0
        self._warn_fired = False
        self._abort_fired = False
        self._publish(CORD_RESET, {"ts": self._last_reset_t})

    # -- internals --------------------------------------------------------

    def _classify(self) -> str:
        """Map current |wrap_rad| to the state literal."""
        mag = abs(self._wrap_rad)
        if mag >= self.abort_rad:
            return "abort"
        if mag >= self.warn_rad:
            return "warn"
        return "ok"

    def _snapshot(self) -> CordState:
        """Build a fresh CordState for the wire format."""
        return CordState(
            state=self._classify(),
            wrap_rad=self._wrap_rad,
            last_reset_t=self._last_reset_t,
        )

    def _publish(self, channel: str, payload: dict) -> None:
        """Publish via the Bus if it has a publish() method; else event_log."""
        pub = getattr(self.bus, "publish", None)
        if callable(pub):
            try:
                pub(channel, payload)
                return
            except TypeError:
                # Some buses use publish(payload, channel=...) — try once more.
                try:
                    pub(payload)
                    return
                except Exception:
                    pass
        log = getattr(self.bus, "log", None)
        if callable(log):
            log({"event": channel, **payload})
