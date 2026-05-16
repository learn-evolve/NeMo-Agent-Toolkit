"""Safety envelope presets (§40): minimal (default) / moderate / strict.

Three concrete classes implement the SafetyChecker Protocol from the Spine.
A `make_envelope()` factory reads HARNESS_SAFETY_PRESET and returns the
right one. Under `minimal`, most predictive checks are downgraded to
log-only — the bot is small, "let it fail" is the design (see §40.1).
"""

from __future__ import annotations

import math
import os
import time
from typing import Any

try:  # Spine — may not exist in this worktree.
    from harness_control.schemas import SafetyVerdict  # type: ignore
    from harness_control.contracts import SafetyChecker  # type: ignore
    from harness_control.errors import SafetyError  # type: ignore
    from harness_control.config import settings  # type: ignore
except Exception:  # pragma: no cover — local fallbacks for isolated worktree.
    from dataclasses import dataclass, field

    @dataclass
    class SafetyVerdict:  # type: ignore[no-redef]
        """Local shim mirroring Spine SafetyVerdict."""

        verdict: str = "ok"  # ok | warn | abort | clip
        reason: str | None = None
        clipped_vec: list[float] | None = None

        @classmethod
        def ok(cls, reason: str | None = None) -> "SafetyVerdict":
            """Return an ok verdict."""
            return cls(verdict="ok", reason=reason)

        @classmethod
        def warn(cls, reason: str | None = None) -> "SafetyVerdict":
            """Return a warn verdict."""
            return cls(verdict="warn", reason=reason)

        @classmethod
        def abort(cls, reason: str | None = None, clipped_vec: list[float] | None = None) -> "SafetyVerdict":
            """Return an abort verdict."""
            return cls(verdict="abort", reason=reason, clipped_vec=clipped_vec)

        @classmethod
        def clip(cls, clipped_vec: list[float], reason: str | None = None) -> "SafetyVerdict":
            """Return a clip verdict."""
            return cls(verdict="clip", reason=reason, clipped_vec=clipped_vec)

    class SafetyChecker:  # type: ignore[no-redef]
        """Local shim Protocol."""

        def check(self, qpos, qvel, world, intended_delta):  # noqa: D401
            """Run the safety check."""
            raise NotImplementedError

    class SafetyError(Exception):  # type: ignore[no-redef]
        """Local shim for SafetyError."""

    class _Settings:
        cord_warn_rad: float = float(os.environ.get("HARNESS_CORD_WRAP_WARN_RAD", 4 * math.pi))
        cord_abort_rad: float = float(os.environ.get("HARNESS_CORD_WRAP_ABORT_RAD", 8 * math.pi))
        safety_floor_z_m: float = float(os.environ.get("HARNESS_SAFETY_FLOOR_Z_M", 0.0))
        safety_preset: str = os.environ.get("HARNESS_SAFETY_PRESET", "minimal").lower()
        let_it_fail: bool = bool(int(os.environ.get("HARNESS_LET_IT_FAIL", "1")))
        harness_root: str = os.environ.get(
            "HARNESS_ROOT", os.path.expanduser("~/.learning-harness")
        )

    settings = _Settings()  # type: ignore[assignment]


# Sensible per-joint defaults (radians and rad/s). Real values come from
# anatomy_<bot>.pkl when available; these are conservative fallbacks so the
# checker is never blind.
_DEFAULT_HARD_LIMIT_RAD: float = math.pi  # ±180° generic
_DEFAULT_QD_MAX: float = 3.14  # rad/s
_DEFAULT_QDD_MAX: float = 12.0  # rad/s²
_SOFT_LIMIT_MARGIN_RAD: float = math.radians(5.0)
_STRICT_VEL_SCALE: float = 0.5
_STRICT_ACC_SCALE: float = 0.3
_CALIB_FRESHNESS_S: float = 24 * 3600.0  # 24 h

# Reason-string marker used to convey "log_only" intent (since SafetyVerdict
# carries no `meta` field). Callers can grep for this token.
_LOG_ONLY_TAG: str = "log_only"


def _joint_hard_limits(world: dict) -> list[tuple[float, float]] | None:
    """Pull (lo, hi) hard limits out of world['joint_limits'] if present."""
    lim = world.get("joint_limits") if isinstance(world, dict) else None
    if not lim:
        return None
    out: list[tuple[float, float]] = []
    for entry in lim:
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            out.append((float(entry[0]), float(entry[1])))
    return out or None


def _joint_qd_max(world: dict) -> list[float] | None:
    """Per-joint velocity caps (rad/s)."""
    qd = world.get("qd_max") if isinstance(world, dict) else None
    if qd is None:
        return None
    return [float(v) for v in qd]


def _joint_qdd_max(world: dict) -> list[float] | None:
    """Per-joint acceleration caps (rad/s²)."""
    qdd = world.get("qdd_max") if isinstance(world, dict) else None
    if qdd is None:
        return None
    return [float(v) for v in qdd]


def _ee_z(world: dict) -> float | None:
    """Return current end-effector z (m) from world['ee_xyz'] if available."""
    ee = world.get("ee_xyz") if isinstance(world, dict) else None
    if ee is None or len(ee) < 3:
        return None
    return float(ee[2])


def _capsules(world: dict) -> list[dict] | None:
    """Return capsule SDF list from world or None."""
    caps = world.get("capsules") if isinstance(world, dict) else None
    return caps if isinstance(caps, list) else None


def _cord_wrap_rad(world: dict) -> float:
    """Read |cord wrap| from world['cord_wrap_rad']."""
    val = world.get("cord_wrap_rad", 0.0) if isinstance(world, dict) else 0.0
    try:
        return abs(float(val))
    except (TypeError, ValueError):
        return 0.0


def _capsule_pairs_min_dist(caps: list[dict]) -> tuple[str, str, float] | None:
    """Cheap N² capsule SDF check. Returns the closest (a, b, dist) or None."""
    closest: tuple[str, str, float] | None = None
    for i in range(len(caps)):
        a = caps[i]
        ax, ay, az = a.get("xyz", (0.0, 0.0, 0.0))
        ar = float(a.get("radius", 0.02))
        an = a.get("name", f"link_{i}")
        for j in range(i + 1, len(caps)):
            b = caps[j]
            # Skip adjacent links (parent/child) — they always touch.
            if a.get("parent") == b.get("name") or b.get("parent") == a.get("name"):
                continue
            bx, by, bz = b.get("xyz", (0.0, 0.0, 0.0))
            br = float(b.get("radius", 0.02))
            bn = b.get("name", f"link_{j}")
            d = math.sqrt((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2) - (ar + br)
            if closest is None or d < closest[2]:
                closest = (an, bn, d)
    return closest


class MinimalEnvelope(SafetyChecker):
    """Hardware/motor only. Cord abort still enforced; warn is log-only.

    Self-collision and ground checks are disabled. Joint hard-limits are
    recorded (the motor itself stops the joint). Returns SafetyVerdict.ok
    for envelope-edge cases so the bot can explore.
    """

    name: str = "minimal"

    def __init__(self) -> None:
        """Construct the minimal envelope."""
        self.cord_warn_rad: float = float(getattr(settings, "cord_warn_rad", 4 * math.pi))
        self.cord_abort_rad: float = float(getattr(settings, "cord_abort_rad", 8 * math.pi))

    def check(
        self,
        qpos: list[float],
        qvel: list[float],
        world: dict,
        intended_delta: dict,
    ) -> SafetyVerdict:
        """Run minimal-preset checks."""
        # Cord abort — enforced under all presets (see §40.1).
        wrap = _cord_wrap_rad(world)
        if wrap >= self.cord_abort_rad:
            return SafetyVerdict.abort(
                reason=f"cord_wrap_abort:{wrap:.2f}rad preset={self.name}",
            )
        # Joint hard limit — only the offending joint, but envelope still aborts.
        limits = _joint_hard_limits(world)
        if limits is not None:
            for i, (lo, hi) in enumerate(limits):
                if i >= len(qpos):
                    break
                if qpos[i] < lo or qpos[i] > hi:
                    return SafetyVerdict.abort(
                        reason=f"joint_hard_limit:j{i} preset={self.name}",
                    )
        # Cord warn → warn (log-only behavior is policy upstream).
        if wrap >= self.cord_warn_rad:
            return SafetyVerdict.warn(
                reason=f"cord_wrap_warn:{wrap:.2f}rad preset={self.name} {_LOG_ONLY_TAG}",
            )
        return SafetyVerdict.ok("minimal:pass")


class ModerateEnvelope(MinimalEnvelope):
    """Adds soft joint limits, predictive self-collision, ground floor."""

    name: str = "moderate"

    def __init__(self) -> None:
        """Construct the moderate envelope."""
        super().__init__()
        self.soft_margin_rad: float = _SOFT_LIMIT_MARGIN_RAD
        self.floor_z_m: float = max(float(getattr(settings, "safety_floor_z_m", 0.02)), 0.02)

    def check(
        self,
        qpos: list[float],
        qvel: list[float],
        world: dict,
        intended_delta: dict,
    ) -> SafetyVerdict:
        """Run moderate-preset checks."""
        base = super().check(qpos, qvel, world, intended_delta)
        if base.verdict == "abort":
            return base
        # Soft joint limits — abort if within margin of hard limit.
        limits = _joint_hard_limits(world)
        if limits is not None:
            for i, (lo, hi) in enumerate(limits):
                if i >= len(qpos):
                    break
                if qpos[i] <= lo + self.soft_margin_rad or qpos[i] >= hi - self.soft_margin_rad:
                    return SafetyVerdict.abort(
                        reason=f"joint_soft_limit:j{i} preset={self.name}",
                    )
        # Ground floor.
        z = _ee_z(world)
        if z is not None and z < self.floor_z_m:
            return SafetyVerdict.abort(
                reason=f"ground_collision:z={z:.4f} preset={self.name}",
            )
        # Predictive self-collision via capsule SDF.
        caps = _capsules(world)
        if caps:
            hit = _capsule_pairs_min_dist(caps)
            if hit is not None and hit[2] <= 0.0:
                return SafetyVerdict.abort(
                    reason=f"self_collision:{hit[0]}<->{hit[1]}:{hit[2]:.4f}m preset={self.name}",
                )
        return base


class StrictEnvelope(ModerateEnvelope):
    """Adds velocity/acceleration caps and pre-trial calibration freshness."""

    name: str = "strict"

    def __init__(self) -> None:
        """Construct the strict envelope."""
        super().__init__()
        self.vel_scale: float = _STRICT_VEL_SCALE
        self.acc_scale: float = _STRICT_ACC_SCALE
        self.calib_max_age_s: float = _CALIB_FRESHNESS_S

    def check(
        self,
        qpos: list[float],
        qvel: list[float],
        world: dict,
        intended_delta: dict,
    ) -> SafetyVerdict:
        """Run strict-preset checks."""
        base = super().check(qpos, qvel, world, intended_delta)
        if base.verdict == "abort":
            return base
        # Calibration freshness.
        ts = world.get("calibration_ts") if isinstance(world, dict) else None
        if ts is not None:
            age = max(0.0, time.time() - float(ts))
            if age > self.calib_max_age_s:
                return SafetyVerdict.abort(
                    reason=f"calibration_stale:{age:.0f}s preset={self.name}",
                )
        # Velocity caps (scaled).
        qd_max = _joint_qd_max(world)
        if qd_max is not None:
            for i, qd in enumerate(qvel):
                if i >= len(qd_max):
                    break
                cap = qd_max[i] * self.vel_scale
                if abs(qd) > cap:
                    return SafetyVerdict.abort(
                        reason=f"velocity_cap:j{i}:{qd:.3f}>{cap:.3f} preset={self.name}",
                    )
        else:
            # Fall back to a generic cap so strict is never permissive.
            cap = _DEFAULT_QD_MAX * self.vel_scale
            for i, qd in enumerate(qvel):
                if abs(qd) > cap:
                    return SafetyVerdict.abort(
                        reason=f"velocity_cap_default:j{i}:{qd:.3f}>{cap:.3f} preset={self.name}",
                    )
        # Acceleration caps using intended_delta velocities if given.
        ddq = intended_delta.get("qdd") if isinstance(intended_delta, dict) else None
        qdd_max = _joint_qdd_max(world)
        if ddq is not None:
            for i, a in enumerate(ddq):
                cap = (qdd_max[i] if (qdd_max and i < len(qdd_max)) else _DEFAULT_QDD_MAX)
                cap *= self.acc_scale
                if abs(float(a)) > cap:
                    return SafetyVerdict.abort(
                        reason=f"accel_cap:j{i}:{a:.3f}>{cap:.3f} preset={self.name}",
                    )
        return base


_PRESETS: dict[str, type[SafetyChecker]] = {
    "minimal": MinimalEnvelope,
    "moderate": ModerateEnvelope,
    "strict": StrictEnvelope,
}


def make_envelope(preset: str | None = None) -> SafetyChecker:
    """Construct the SafetyChecker for the current HARNESS_SAFETY_PRESET."""
    name = (preset or getattr(settings, "safety_preset", None) or "minimal").lower()
    cls = _PRESETS.get(name)
    if cls is None:
        raise SafetyError(f"unknown safety preset: {name!r}")
    return cls()
