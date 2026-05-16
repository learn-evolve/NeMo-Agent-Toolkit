"""Evaluator: synthetic trial outcomes → eval.json with correct CI + schema."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

import pytest

from harness_evolution.eval import EvalAggregate, Evaluator
from harness_evolution.policies import wilson_ci_95


class _FakeRunner:
    """Trial runner that yields pre-baked outcomes in order."""

    def __init__(self, outcomes: list[str]) -> None:
        """Seed the runner with a list of outcome strings to replay."""
        self._iter: Iterator[str] = iter(outcomes)

    def run(self, spec: dict[str, Any]) -> dict[str, Any]:
        """Return a TrialResult-shaped dict drawn from the seeded outcomes."""
        outcome = next(self._iter)
        return {
            "trial_id": spec.get("trial_id", "?"),
            "outcome": outcome,
            "duration_s": 1.5,
            "metrics": {},
            "episode_path": None,
            "rosbag_path": None,
            "video_paths": [],
            "replan_count": 0,
            "judge_notes": None,
        }


def test_run_eval_writes_schema_and_correct_rate(tmp_path: Path) -> None:
    """7/20 successes → success_rate=0.35; schema fields present."""
    outcomes = ["success"] * 7 + ["failure_timeout"] * 13
    runner = _FakeRunner(outcomes)
    ev = Evaluator(
        lambda skill, branch: runner,
        runs_root=tmp_path, pr_delta_threshold_pp=12,
    )
    agg = ev.run_eval(
        "pick_socks", "skill/pick_socks/exp-X", 20, exp_id="exp-X",
    )
    assert isinstance(agg, EvalAggregate)
    assert agg.n_trials == 20
    assert agg.n_success == 7
    assert agg.success_rate == pytest.approx(0.35)
    expected_low, expected_high = wilson_ci_95(7, 20)
    assert agg.ci_95_low == pytest.approx(expected_low)
    assert agg.ci_95_high == pytest.approx(expected_high)
    assert agg.per_failure_kind == {"failure_timeout": 13}
    assert agg.pr_delta_threshold_pp == 12
    written = tmp_path / "exp-X" / "eval.json"
    assert written.is_file()
    data = json.loads(written.read_text())
    for k in ("skill", "n_trials", "success_rate", "ci_95_low", "ci_95_high",
              "per_failure_kind", "started_at", "finished_at"):
        assert k in data


def test_run_eval_rejects_non_positive_n(tmp_path: Path) -> None:
    """n_trials must be > 0."""
    runner = _FakeRunner([])
    ev = Evaluator(lambda s, b: runner, runs_root=tmp_path)
    with pytest.raises(Exception):
        ev.run_eval("x", "b", 0)


def test_run_eval_reads_env_threshold(monkeypatch: pytest.MonkeyPatch,
                                      tmp_path: Path) -> None:
    """When pr_delta_threshold_pp is unset the env var wins."""
    monkeypatch.setenv("HARNESS_PR_DELTA_THRESHOLD_PP", "7")
    runner = _FakeRunner(["success", "success"])
    ev = Evaluator(lambda s, b: runner, runs_root=tmp_path)
    agg = ev.run_eval("x", "b", 2, exp_id="env-test")
    assert agg.pr_delta_threshold_pp == 7


def test_run_eval_wilson_reference_values(tmp_path: Path) -> None:
    """50/100 should match the standard Wilson 95% values within 0.01."""
    outcomes = ["success"] * 50 + ["failure_timeout"] * 50
    runner = _FakeRunner(outcomes)
    ev = Evaluator(lambda s, b: runner, runs_root=tmp_path)
    agg = ev.run_eval("x", "b", 100, exp_id="ref")
    assert agg.success_rate == pytest.approx(0.50)
    assert agg.ci_95_low == pytest.approx(0.404, abs=0.01)
    assert agg.ci_95_high == pytest.approx(0.596, abs=0.01)
