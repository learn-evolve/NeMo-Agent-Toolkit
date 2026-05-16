"""End-to-end TrialRunner test on InMemoryBus + FakeSensors + FakeRobot.

Covers:
- successful trial produces a valid episode.h5 (innate-os layout)
- all sidecars exist
- ctl.trial.{start,go,stop,result} are emitted in order
- a failing skill retries (mechanical) up to the policy cap
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import h5py
import numpy as np
import pytest
from PIL import Image

from harness_control.channels import (
    CTL_TRIAL_GO, CTL_TRIAL_RESULT, CTL_TRIAL_START, CTL_TRIAL_STOP,
)
from harness_control.robot_fake import FakeRobotConsumer
from harness_control.testing import InMemoryBus
from harness_control.trial_runner import TrialRunner


def _jpeg(h: int = 8, w: int = 8, c: int = 64) -> bytes:
    """Cheap JPEG used to fill camera channels in fake obs frames."""
    arr = np.full((h, w, 3), c, dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="JPEG")
    return buf.getvalue()


class _TrivialSkill:
    """Minimal closed-loop skill: succeeds after `success_after_ticks` ticks."""

    name = "trivial"

    def __init__(self, success_after_ticks: int = 2, n_joints: int = 6) -> None:
        """Configure how many ticks until success() flips True."""
        self.success_after_ticks = success_after_ticks
        self.n_joints = n_joints
        self._ticks = 0
        self.setup_calls = 0
        self.teardown_calls = 0
        self.metadata = {
            "retry_policy": {
                "max_total_attempts": 3,
                "attempt_timeout_s": 5.0,
                "trial_timeout_s": 30.0,
            }
        }

    def setup(self, trial):
        self.setup_calls += 1
        self._ticks = 0

    def teardown(self, trial):
        self.teardown_calls += 1

    def perceive(self, obs):
        return {"ticks": self._ticks}

    def plan(self, perc, attempt, strategy):
        return {"attempt": attempt, "strategy": strategy}

    def act(self, plan, obs):
        self._ticks += 1
        return {
            "kind": "joint",
            "vec": [0.01 * self._ticks] * self.n_joints,
            "source": "skill",
        }

    def success(self, obs, perc):
        return self._ticks >= self.success_after_ticks

    def failure(self, obs, perc):
        return None

    def on_attempt_end(self, outcome):
        # If we failed, retry once.
        return {"retry": not outcome.get("success", False)}


class _AlwaysFailSkill(_TrivialSkill):
    """Skill that fails every attempt; used to exercise retry tier."""

    name = "always_fail"

    def success(self, obs, perc):
        return False

    def failure(self, obs, perc):
        # Trigger a failure after a couple of ticks so the attempt ends fast.
        if self._ticks >= 1:
            return "stuck"
        return None


def _latest_obs_factory(n_joints: int = 6):
    """Return a callable producing fake ObservationFrames each tick."""
    state = {"seq": 0}

    def fn():
        s = state["seq"]
        state["seq"] = s + 1
        return {
            "trial_id": "tid",
            "seq": s,
            "proprio": {
                "qpos": [0.01 * s] * n_joints,
                "qvel": [0.001 * s] * n_joints,
                "ft": None,
            },
            "images": {
                "cam_1": {"bytes": _jpeg(c=s % 200)},
                "cam_2": {"bytes": _jpeg(c=(s * 2) % 200)},
            },
        }
    return fn


def test_successful_trial_writes_episode_and_sidecars(tmp_path: Path) -> None:
    """Happy path: trivial skill, single attempt, valid episode + sidecars."""
    bus = InMemoryBus()
    skill = _TrivialSkill(success_after_ticks=3, n_joints=6)
    robot = FakeRobotConsumer(bus=bus, trial_id="trial-1", n_joints=6)
    robot.start()

    runner = TrialRunner(
        bus=bus, skill=skill, runs_root=tmp_path, exp_id="exp-A",
        skill_version="0a1b2c3", latest_obs=_latest_obs_factory(6),
        tick_hz=1000.0,  # fast loop so we don't wait
    )
    spec = {
        "trial_id": "trial-1",
        "skill": "trivial",
        "skill_version": "0a1b2c3",
        "conditions": {"object_pose": [0.3, -0.1, 0.05]},
        "timeout_s": 30,
    }
    result = runner.run(spec)
    robot.stop()

    assert result["outcome"] == "success", result
    assert result["metrics"]["n_attempts"] >= 1
    assert skill.setup_calls == 1
    assert skill.teardown_calls == 1

    # Bus events emitted in canonical order.
    channels = [c for c, _ in bus.published]
    assert CTL_TRIAL_START in channels
    assert CTL_TRIAL_GO in channels
    assert CTL_TRIAL_STOP in channels
    assert CTL_TRIAL_RESULT in channels
    assert channels.index(CTL_TRIAL_START) < channels.index(CTL_TRIAL_GO)
    assert channels.index(CTL_TRIAL_GO) < channels.index(CTL_TRIAL_STOP)
    assert channels.index(CTL_TRIAL_STOP) < channels.index(CTL_TRIAL_RESULT)

    # Episode .h5 exists with the canonical innate-os layout.
    ep = Path(result["episode_path"])
    assert ep.exists()
    with h5py.File(ep, "r") as f:
        assert "action" in f
        assert "observations/qpos" in f
        assert "observations/qvel" in f
        assert "observations/images/camera_1" in f
        assert "observations/images/camera_2" in f
        assert f["action"].shape[0] >= 1
        assert f.attrs["outcome"] == "success"
        assert f.attrs["trial_id"] == "trial-1"
        assert f.attrs["skill"] == "trivial"
        assert json.loads(f.attrs["conditions"])["object_pose"] == [0.3, -0.1, 0.05]

    # Sidecars all present.
    trial_dir = ep.parent
    expected = [
        "plan_history.jsonl", "actions.jsonl", "chunks.jsonl",
        "narration.jsonl", "annotations.jsonl", "log.jsonl",
        "llm_traces.jsonl", "trial.json", "episode.h5",
    ]
    for fname in expected:
        assert (trial_dir / fname).exists(), f"missing sidecar: {fname}"

    # log.jsonl contains a trial.result line.
    log_text = (trial_dir / "log.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line)["event"] for line in log_text]
    assert "trial.start" in events
    assert "trial.go" in events
    assert "trial.result" in events

    # actions.jsonl contains at least one tick.
    a_lines = (trial_dir / "actions.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(a_lines) >= 1


def test_failing_skill_retries_until_cap(tmp_path: Path) -> None:
    """Max attempts in metadata caps the attempt loop; outcome != success."""
    bus = InMemoryBus()
    skill = _AlwaysFailSkill(n_joints=6)
    runner = TrialRunner(
        bus=bus, skill=skill, runs_root=tmp_path, exp_id="exp-B",
        skill_version="v0", latest_obs=_latest_obs_factory(6),
        tick_hz=1000.0,
    )
    result = runner.run({"trial_id": "trial-2", "skill": "always_fail",
                          "conditions": {}})
    assert result["outcome"] != "success"
    # `max_total_attempts=3` in metadata, so we should see attempts == 3.
    assert result["metrics"]["n_attempts"] == 3
    # Sidecar present even on failure.
    trial_dir = Path(result["episode_path"]).parent
    assert (trial_dir / "log.jsonl").exists()
    # Failure episode still wrote a seed tick so the .h5 has shape information.
    with h5py.File(result["episode_path"], "r") as f:
        assert f["action"].shape[0] >= 1


def test_env_override_max_attempts(tmp_path: Path, monkeypatch) -> None:
    """HARNESS_SKILL_MAX_ATTEMPTS bounds attempts when skill meta is absent."""
    monkeypatch.setenv("HARNESS_SKILL_MAX_ATTEMPTS", "2")

    bus = InMemoryBus()
    skill = _AlwaysFailSkill(n_joints=6)
    # Strip the metadata so we fall back to env values.
    skill.metadata = {}
    runner = TrialRunner(
        bus=bus, skill=skill, runs_root=tmp_path, exp_id="exp-C",
        skill_version="v0", latest_obs=_latest_obs_factory(6),
        tick_hz=1000.0,
    )
    result = runner.run({"trial_id": "trial-3", "skill": "always_fail",
                          "conditions": {}})
    assert result["metrics"]["n_attempts"] == 2
