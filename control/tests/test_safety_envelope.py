"""Tests for the three SafetyChecker presets."""

import math

import pytest

from harness_control.safety_envelope import (
    MinimalEnvelope,
    ModerateEnvelope,
    StrictEnvelope,
    make_envelope,
)


def _world(**kw):
    """Helper that returns a minimal world dict, overridden by kwargs."""
    base = {
        "joint_limits": [(-math.pi, math.pi)] * 6,
        "qd_max": [3.0] * 6,
        "qdd_max": [12.0] * 6,
        "ee_xyz": (0.20, 0.0, 0.30),
        "cord_wrap_rad": 0.0,
        "capsules": [],
    }
    base.update(kw)
    return base


# -- MinimalEnvelope ---------------------------------------------------------


def test_minimal_envelope_edge_passes():
    """At the envelope edge, minimal returns ok (no soft margin)."""
    env = MinimalEnvelope()
    qpos = [math.pi - 0.001] + [0.0] * 5  # 0.06° from hard limit
    qvel = [0.0] * 6
    v = env.check(qpos, qvel, _world(), {})
    assert v.verdict == "ok"


def test_minimal_ground_at_z_0_001_passes():
    """Ground check disabled under minimal — z = 1 mm is fine."""
    env = MinimalEnvelope()
    v = env.check([0.0] * 6, [0.0] * 6, _world(ee_xyz=(0.0, 0.0, 0.001)), {})
    assert v.verdict == "ok"


def test_minimal_cord_warn_log_only_at_1000deg():
    """Cord wrap at 1000° (≈ 17.45 rad) → warn (log-only), not abort."""
    env = MinimalEnvelope()
    wrap = math.radians(1000.0)  # ≈ 17.45 rad
    v = env.check([0.0] * 6, [0.0] * 6, _world(cord_wrap_rad=wrap), {})
    assert v.verdict == "warn"
    assert "log_only" in (v.reason or "")


def test_minimal_cord_abort_at_1500deg():
    """Cord wrap at 1500° (≈ 26.18 rad) exceeds 8π ≈ 25.13 → abort."""
    env = MinimalEnvelope()
    wrap = math.radians(1500.0)
    v = env.check([0.0] * 6, [0.0] * 6, _world(cord_wrap_rad=wrap), {})
    assert v.verdict == "abort"
    assert "cord_wrap_abort" in (v.reason or "")


def test_minimal_self_collision_disabled():
    """Capsule self-collision is not enforced under minimal."""
    env = MinimalEnvelope()
    caps = [
        {"name": "a", "xyz": (0.0, 0.0, 0.0), "radius": 0.05},
        {"name": "b", "xyz": (0.05, 0.0, 0.0), "radius": 0.05},
    ]
    v = env.check([0.0] * 6, [0.0] * 6, _world(capsules=caps), {})
    assert v.verdict == "ok"


# -- ModerateEnvelope --------------------------------------------------------


def test_moderate_ground_at_z_0_001_aborts():
    """Ground check enforced at 2 cm floor under moderate."""
    env = ModerateEnvelope()
    v = env.check([0.0] * 6, [0.0] * 6, _world(ee_xyz=(0.0, 0.0, 0.001)), {})
    assert v.verdict == "abort"
    assert "ground_collision" in (v.reason or "")


def test_moderate_soft_limit_5deg_from_hard():
    """5° from hard limit triggers soft-limit abort under moderate."""
    env = ModerateEnvelope()
    qpos = [math.pi - math.radians(4.0)] + [0.0] * 5
    v = env.check(qpos, [0.0] * 6, _world(), {})
    assert v.verdict == "abort"
    assert "joint_soft_limit" in (v.reason or "")


def test_moderate_predictive_self_collision():
    """Overlapping capsules abort under moderate."""
    env = ModerateEnvelope()
    caps = [
        {"name": "torso", "xyz": (0.0, 0.0, 0.0), "radius": 0.05},
        {"name": "j5",    "xyz": (0.02, 0.0, 0.0), "radius": 0.05},
    ]
    v = env.check([0.0] * 6, [0.0] * 6, _world(capsules=caps), {})
    assert v.verdict == "abort"
    assert "self_collision" in (v.reason or "")


# -- StrictEnvelope ----------------------------------------------------------


def test_strict_velocity_above_cap_fails():
    """A joint velocity above 50% of qd_max aborts under strict."""
    env = StrictEnvelope()
    qd = [0.0] * 6
    qd[2] = 2.5  # qd_max=3.0 → cap=1.5 → 2.5 > 1.5
    v = env.check([0.0] * 6, qd, _world(), {})
    assert v.verdict == "abort"
    assert "velocity_cap" in (v.reason or "")


def test_strict_acceleration_cap():
    """An intended acceleration over 30% of qdd_max aborts under strict."""
    env = StrictEnvelope()
    intent = {"qdd": [0.0, 0.0, 5.0, 0.0, 0.0, 0.0]}  # cap=12*0.3=3.6
    v = env.check([0.0] * 6, [0.0] * 6, _world(), intent)
    assert v.verdict == "abort"
    assert "accel_cap" in (v.reason or "")


def test_strict_calibration_stale_aborts():
    """Calibration older than 24 h aborts under strict."""
    env = StrictEnvelope()
    import time

    v = env.check(
        [0.0] * 6,
        [0.0] * 6,
        _world(calibration_ts=time.time() - 48 * 3600.0),
        {},
    )
    assert v.verdict == "abort"
    assert "calibration_stale" in (v.reason or "")


# -- Factory ----------------------------------------------------------------


def test_make_envelope_default_is_minimal(monkeypatch):
    """Default preset is minimal (per .env / §40)."""
    monkeypatch.delenv("HARNESS_SAFETY_PRESET", raising=False)
    env = make_envelope()
    assert isinstance(env, MinimalEnvelope)


def test_make_envelope_explicit():
    """Explicit names map to the right class."""
    assert isinstance(make_envelope("minimal"), MinimalEnvelope)
    assert isinstance(make_envelope("moderate"), ModerateEnvelope)
    assert isinstance(make_envelope("strict"), StrictEnvelope)


def test_make_envelope_unknown_raises():
    """An unknown preset name raises SafetyError."""
    from harness_control.safety_envelope import SafetyError

    with pytest.raises(SafetyError):
        make_envelope("not-a-preset")
