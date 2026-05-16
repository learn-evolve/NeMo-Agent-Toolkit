"""StubPlanner produces n valid TrialSpecs with varied conditions."""

from __future__ import annotations

from harness_control.schemas import TrialSpec

from harness_evolution import StubPlanner


def test_stub_emits_n_valid_trial_specs() -> None:
    """The stub yields exactly n TrialSpec objects with varied poses."""
    planner = StubPlanner()
    specs = list(
        planner.stream_plan(
            skill="pick_socks",
            baseline_version="abc1234",
            intent="improve recovery from mis-grasp",
            n=5,
            exp_id="exp-20260516T201030Z",
        )
    )
    assert len(specs) == 5
    assert all(isinstance(s, TrialSpec) for s in specs)
    # Conditions vary: trial_ids are distinct and poses differ
    trial_ids = [s.trial_id for s in specs]
    assert len(set(trial_ids)) == 5
    assert trial_ids[0] == "exp-20260516T201030Z-0001"
    assert trial_ids[-1] == "exp-20260516T201030Z-0005"
    poses = [tuple(s.conditions["object_pose"]) for s in specs]
    assert len(set(poses)) == 5
    # Skill + version threaded through
    assert all(s.skill == "pick_socks" for s in specs)
    assert all(s.skill_version == "abc1234" for s in specs)


def test_stub_zero_or_negative_n_yields_nothing() -> None:
    """Edge cases: n<=0 yields an empty stream."""
    planner = StubPlanner()
    assert list(planner.stream_plan("s", "v", "i", 0)) == []
    assert list(planner.stream_plan("s", "v", "i", -3)) == []


def test_stub_propose_returns_list() -> None:
    """propose() is the eager-list adapter."""
    planner = StubPlanner()
    specs = planner.propose("wave", intent="warm up", n=3)
    assert len(specs) == 3
    assert all(isinstance(s, TrialSpec) for s in specs)


def test_stub_is_deterministic_per_exp() -> None:
    """Same exp_id + same n -> same poses (deterministic by design)."""
    p = StubPlanner()
    a = list(p.stream_plan("s", "v", "i", n=4, exp_id="exp-X"))
    b = list(p.stream_plan("s", "v", "i", n=4, exp_id="exp-X"))
    assert [s.conditions["object_pose"] for s in a] == [
        s.conditions["object_pose"] for s in b
    ]
