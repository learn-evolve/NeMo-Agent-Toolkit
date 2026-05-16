"""Eval runner that spawns N trials, aggregates outcomes into eval.json (§9.3 step 5).

The runner reads HARNESS_PR_DELTA_THRESHOLD_PP via the spine settings; the
actual delta check lives in policies.should_open_pr. This module is the
plumbing: spawn → collect → aggregate → write.
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable

from pydantic import BaseModel, ConfigDict, Field

from harness_control.errors import HarnessError

from .policies import wilson_ci_95


class EvalAggregate(BaseModel):
    """Schema written to eval.json."""

    model_config = ConfigDict(extra="forbid")
    skill: str
    branch: str
    exp_id: str | None = None
    n_trials: int
    n_success: int
    success_rate: float
    ci_95_low: float
    ci_95_high: float
    per_failure_kind: dict[str, int] = Field(default_factory=dict)
    durations_s: list[float] = Field(default_factory=list)
    trial_ids: list[str] = Field(default_factory=list)
    pr_delta_threshold_pp: int
    started_at: str
    finished_at: str


def _trial_outcome(result: Any) -> str:
    """Pull the outcome string out of a TrialResult-like object/dict."""
    if isinstance(result, dict):
        return str(result.get("outcome", "failure_exception"))
    return str(getattr(result, "outcome", "failure_exception"))


def _trial_id(result: Any, fallback: str) -> str:
    """Pull trial_id out of a TrialResult-like object/dict."""
    if isinstance(result, dict):
        return str(result.get("trial_id") or fallback)
    return str(getattr(result, "trial_id", fallback))


def _duration(result: Any) -> float:
    """Pull duration_s out of a TrialResult-like object/dict (or 0.0)."""
    if isinstance(result, dict):
        return float(result.get("duration_s") or 0.0)
    return float(getattr(result, "duration_s", 0.0) or 0.0)


class Evaluator:
    """Run N trials of a skill on a branch, then aggregate to eval.json."""

    def __init__(
        self,
        trial_runner_factory: Callable[[str, str], Any],
        *,
        runs_root: str | os.PathLike[str],
        pr_delta_threshold_pp: int | None = None,
    ) -> None:
        """trial_runner_factory(skill, branch) must return an obj with .run(spec)."""
        self.trial_runner_factory = trial_runner_factory
        self.runs_root = Path(runs_root)
        if pr_delta_threshold_pp is None:
            pr_delta_threshold_pp = int(
                os.environ.get("HARNESS_PR_DELTA_THRESHOLD_PP", "10"),
            )
        self.pr_delta_threshold_pp = pr_delta_threshold_pp

    def run_eval(
        self,
        skill: str,
        branch: str,
        n_trials: int,
        *,
        exp_id: str | None = None,
        trial_specs: Iterable[Any] | None = None,
        out_path: str | os.PathLike[str] | None = None,
    ) -> EvalAggregate:
        """Run n_trials, aggregate, write eval.json next to the run dir."""
        if n_trials <= 0:
            raise HarnessError(f"n_trials must be positive: {n_trials}")
        runner = self.trial_runner_factory(skill, branch)
        run_fn = getattr(runner, "run", None)
        if not callable(run_fn):
            raise HarnessError("trial runner has no callable .run()")
        specs = list(trial_specs) if trial_specs is not None else [
            {"skill": skill, "trial_id": f"eval-{i:04d}"} for i in range(n_trials)
        ]
        if len(specs) < n_trials:
            specs.extend(
                {"skill": skill, "trial_id": f"eval-{i:04d}"}
                for i in range(len(specs), n_trials)
            )
        else:
            specs = specs[:n_trials]

        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        outcomes: list[str] = []
        durations: list[float] = []
        trial_ids: list[str] = []
        for i, spec in enumerate(specs):
            result = run_fn(spec)
            outcomes.append(_trial_outcome(result))
            durations.append(_duration(result))
            trial_ids.append(_trial_id(result, f"eval-{i:04d}"))
        finished = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        n_success = sum(1 for o in outcomes if o == "success")
        rate = n_success / n_trials
        ci_low, ci_high = wilson_ci_95(n_success, n_trials)
        per_kind = dict(Counter(o for o in outcomes if o != "success"))

        agg = EvalAggregate(
            skill=skill,
            branch=branch,
            exp_id=exp_id,
            n_trials=n_trials,
            n_success=n_success,
            success_rate=rate,
            ci_95_low=ci_low,
            ci_95_high=ci_high,
            per_failure_kind=per_kind,
            durations_s=durations,
            trial_ids=trial_ids,
            pr_delta_threshold_pp=self.pr_delta_threshold_pp,
            started_at=started,
            finished_at=finished,
        )
        target = (Path(out_path) if out_path is not None
                  else self._default_out_path(skill, branch, exp_id))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(agg.model_dump(), indent=2, sort_keys=True))
        return agg

    def _default_out_path(self, skill: str, branch: str, exp_id: str | None) -> Path:
        """Default eval.json location under runs_root/<exp>/eval.json."""
        sub = exp_id or branch.replace("/", "__")
        return self.runs_root / sub / "eval.json"


__all__ = ["EvalAggregate", "Evaluator"]
