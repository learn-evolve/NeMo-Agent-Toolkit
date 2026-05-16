"""Unit tests for the worker_v1 prompt renderer (planning §26.1)."""

from __future__ import annotations

from harness_control.prompts import worker_v1
from harness_control.testing import sample_narration_event, sample_observation_frame, sample_plan


def test_render_returns_string_with_all_required_sections() -> None:
    """SKILL, PLAN, OBS, PEER blocks all appear in the rendered prompt."""
    obs = sample_observation_frame()
    plan = sample_plan()
    peer = sample_narration_event()
    out = worker_v1.render(
        skill="pick_socks",
        skill_version="0a1b2c3",
        plan=plan,
        obs=obs,
        peer=peer,
        history=None,
        bot_id="maurice-01",
    )
    assert isinstance(out, str)
    assert "SKILL:" in out
    assert "pick_socks@0a1b2c3" in out
    assert "PLAN:" in out
    assert plan.phase in out
    assert "OBS:" in out
    assert "qpos:" in out
    assert "PEER:" in out
    assert peer.narration in out
    assert "HISTORY:" in out


def test_render_omits_peer_block_when_no_narration() -> None:
    """When `peer` is None the PEER: header is not emitted."""
    out = worker_v1.render(
        skill="wave",
        skill_version="0.0.1",
        plan=sample_plan(),
        obs=sample_observation_frame(),
        peer=None,
        history=None,
    )
    assert "PEER:" not in out


def test_render_includes_violations_from_extras() -> None:
    """`obs.extras.safety.reasons` shows up in the violations line."""
    obs = sample_observation_frame()
    obs_extras = obs.model_dump()
    obs_extras["extras"] = {"safety": {"reasons": ["near_joint_limit:j5"]}}
    from harness_control.schemas import ObservationFrame
    obs2 = ObservationFrame.model_validate(obs_extras)
    out = worker_v1.render(
        skill="wave",
        skill_version="0.0.1",
        plan=sample_plan(),
        obs=obs2,
        peer=None,
    )
    assert "near_joint_limit:j5" in out


def test_render_history_lists_last_three_actions() -> None:
    """HISTORY shows last 3 actions; older entries are dropped."""
    from harness_control.schemas import Action
    history = [
        Action(trial_id="t", seq=i, kind="joint", vec=[float(i)] * 3, ttl_ms=100)
        for i in range(5)
    ]
    out = worker_v1.render(
        skill="wave",
        skill_version="0.0.1",
        plan=sample_plan(),
        obs=sample_observation_frame(),
        peer=None,
        history=history,
    )
    # Last three are seq 2, 3, 4; first two should be excluded.
    assert "HISTORY:" in out
    assert "joint [4." in out
    assert "joint [3." in out
    assert "joint [2." in out
    assert "joint [0." not in out


def test_render_handles_empty_waypoints() -> None:
    """`plan.waypoints == []` renders `next: []` not a crash."""
    from harness_control.schemas import Plan
    plan = Plan(
        trial_id="t",
        issued_t_robot=0.0,
        phase="approach",
        horizon_s=1.0,
        waypoints=[],
        success_predicate="never",
    )
    out = worker_v1.render(
        skill="wave",
        skill_version="0.0.1",
        plan=plan,
        obs=sample_observation_frame(),
    )
    assert "next:         []" in out
