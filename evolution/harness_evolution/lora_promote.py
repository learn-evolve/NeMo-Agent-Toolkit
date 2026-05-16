"""A/B promote a LoRA adapter for the fast executor (§17.4).

Interleaves A (baseline) and B (candidate) trials, then gates promotion on
+Δpp threshold AND lower_ci_95 > 0. On promote, writes state/active_adapter.json;
keeps a rollback history. Trial runner is injected so tests can mock it.
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from harness_control.errors import HarnessError

from .policies import (
    EvalSummary,
    PromoteSettings,
    should_promote_adapter,
    wilson_ci_95,
)


class AdapterPointer(BaseModel):
    """state/active_adapter.json schema (one per skill)."""

    model_config = ConfigDict(extra="forbid")
    skill: str
    active_adapter: str
    baseline_adapter: str | None = None
    version: int = 1
    promoted_at: str
    history: list[dict[str, Any]] = Field(default_factory=list)


@dataclass
class ABResult:
    """Outcome of one ab_promote() call."""

    promoted: bool
    reason: str
    candidate_eval: EvalSummary
    baseline_eval: EvalSummary
    pointer_path: str
    new_version: int


def _outcome(result: Any) -> str:
    """Pull the outcome string out of a TrialResult-like object/dict."""
    if isinstance(result, dict):
        return str(result.get("outcome", "failure_exception"))
    return str(getattr(result, "outcome", "failure_exception"))


def _aggregate(outcomes: list[str]) -> EvalSummary:
    """Aggregate a list of outcome strings into an EvalSummary."""
    n = len(outcomes)
    n_success = sum(1 for o in outcomes if o == "success")
    rate = (n_success / n) if n else 0.0
    low, high = wilson_ci_95(n_success, n) if n else (0.0, 0.0)
    per_kind = dict(Counter(o for o in outcomes if o != "success"))
    return EvalSummary(
        success_rate=rate, n_trials=n,
        ci_95_low=low, ci_95_high=high, per_failure_kind=per_kind,
    )


class LoraPromoter:
    """A/B-test a candidate LoRA against the prod adapter, promote on pass."""

    def __init__(
        self,
        trial_runner_factory: Callable[[str, str], Any],
        *,
        state_dir: str | os.PathLike[str] = "state",
        settings: PromoteSettings | None = None,
        history_keep: int = 3,
    ) -> None:
        """factory(skill, adapter) must return a runner with .run(spec)."""
        self.trial_runner_factory = trial_runner_factory
        self.state_dir = Path(state_dir)
        self.settings = settings or PromoteSettings()
        self.history_keep = history_keep

    def ab_promote(
        self,
        skill: str,
        candidate_adapter: str,
        baseline_adapter: str,
        n_trials: int,
    ) -> ABResult:
        """Run interleaved trials, return promotion decision and update pointer if promoting."""
        if n_trials < self.settings.n_trials_min:
            raise HarnessError(
                f"n_trials={n_trials} < n_trials_min={self.settings.n_trials_min}",
            )
        cand_runner = self.trial_runner_factory(skill, candidate_adapter)
        base_runner = self.trial_runner_factory(skill, baseline_adapter)
        cand_outcomes: list[str] = []
        base_outcomes: list[str] = []
        # Interleaved: even i → candidate, odd i → baseline. Equal counts ensured.
        for i in range(n_trials):
            spec = {"skill": skill, "trial_id": f"ab-{i:04d}"}
            cand_outcomes.append(_outcome(cand_runner.run(spec)))
            base_outcomes.append(_outcome(base_runner.run(spec)))
        cand_eval = _aggregate(cand_outcomes)
        base_eval = _aggregate(base_outcomes)
        ok, reason = should_promote_adapter(cand_eval, base_eval, self.settings)
        ptr_path = self._pointer_path(skill)
        new_version = self._next_version(skill)
        if ok:
            self._write_pointer(
                skill, candidate_adapter, baseline_adapter,
                new_version, reason, cand_eval, base_eval,
            )
        return ABResult(
            promoted=ok, reason=reason,
            candidate_eval=cand_eval, baseline_eval=base_eval,
            pointer_path=str(ptr_path), new_version=new_version,
        )

    # -- pointer file ---------------------------------------------------------

    def rollback(self, skill: str, version: int) -> AdapterPointer:
        """Restore a previous pointer version from history; raises if not found."""
        ptr = self.read_pointer(skill)
        if ptr is None:
            raise HarnessError(f"no pointer to roll back for skill={skill}")
        match = next(
            (h for h in ptr.history if int(h.get("version", -1)) == version),
            None,
        )
        if match is None:
            raise HarnessError(
                f"version {version} not in history for skill={skill}",
            )
        new_history = [h for h in ptr.history if h is not match]
        new_history.append({
            "version": ptr.version,
            "active_adapter": ptr.active_adapter,
            "baseline_adapter": ptr.baseline_adapter,
            "promoted_at": ptr.promoted_at,
            "rolled_back_from": True,
        })
        new = AdapterPointer(
            skill=skill,
            active_adapter=str(match.get("active_adapter")),
            baseline_adapter=match.get("baseline_adapter"),
            version=int(match.get("version", 1)),
            promoted_at=str(match.get("promoted_at") or self._now_iso()),
            history=new_history[-self.history_keep:],
        )
        path = self._pointer_path(skill)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new.model_dump(), indent=2, sort_keys=True))
        return new

    def read_pointer(self, skill: str) -> AdapterPointer | None:
        """Read state/<skill>_active_adapter.json or None if absent."""
        p = self._pointer_path(skill)
        if not p.is_file():
            return None
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError as exc:
            raise HarnessError(f"pointer is not valid JSON: {exc}") from exc
        # Filter to the AdapterPointer schema; audit-only fields are ignored.
        allowed = set(AdapterPointer.model_fields)
        clean = {k: v for k, v in data.items() if k in allowed}
        return AdapterPointer(**clean)

    def _next_version(self, skill: str) -> int:
        """Return next version number for a skill (1-based)."""
        cur = self.read_pointer(skill)
        return (cur.version + 1) if cur else 1

    def _pointer_path(self, skill: str) -> Path:
        """File location for the active-adapter pointer of a skill."""
        return self.state_dir / f"{skill}_active_adapter.json"

    def _write_pointer(
        self,
        skill: str,
        candidate: str,
        baseline: str,
        version: int,
        reason: str,
        cand_eval: EvalSummary,
        base_eval: EvalSummary,
    ) -> None:
        """Write the new pointer; keep last `history_keep` entries."""
        existing = self.read_pointer(skill)
        history: list[dict[str, Any]] = list(existing.history) if existing else []
        if existing is not None:
            history.append({
                "version": existing.version,
                "active_adapter": existing.active_adapter,
                "baseline_adapter": existing.baseline_adapter,
                "promoted_at": existing.promoted_at,
            })
        history = history[-self.history_keep:]
        ptr = AdapterPointer(
            skill=skill,
            active_adapter=candidate,
            baseline_adapter=baseline,
            version=version,
            promoted_at=self._now_iso(),
            history=history,
        )
        path = self._pointer_path(skill)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {**ptr.model_dump(), "reason": reason,
             "candidate_eval": cand_eval.model_dump(),
             "baseline_eval": base_eval.model_dump()},
            indent=2, sort_keys=True,
        ))

    @staticmethod
    def _now_iso() -> str:
        """ISO-8601 UTC timestamp helper."""
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


__all__ = ["ABResult", "AdapterPointer", "LoraPromoter"]
