"""Promotion + reaping rules as pure functions (planning §9.4, §9.5, §17.4).

Every decision is a pure function of input dicts/models — no I/O, no globals.
Callers (PRAgent, BranchManager, LoraPromoter) consume the (bool, reason) pair
to decide whether to act and to log a deterministic explanation.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvalSummary(BaseModel):
    """Aggregate eval.json fields the policies care about."""

    model_config = ConfigDict(extra="forbid")
    success_rate: float
    n_trials: int
    ci_95_low: float | None = None
    ci_95_high: float | None = None
    per_failure_kind: dict[str, int] = Field(default_factory=dict)


class BranchMeta(BaseModel):
    """Minimum information needed to decide whether a branch is reapable."""

    model_config = ConfigDict(extra="forbid")
    name: str
    last_commit_iso: str
    has_open_pr: bool = False
    keep_tag: bool = False


class PromoteSettings(BaseModel):
    """Subset of HARNESS_* knobs read by these policies."""

    model_config = ConfigDict(extra="forbid")
    pr_delta_threshold_pp: int = 10
    branch_retention_days: int = 14
    n_trials_min: int = 20
    lora_delta_threshold_pp: int = 5


def wilson_lower_bound(successes: int, n: int, z: float = 1.96) -> float:
    """Return the Wilson lower 95%-CI bound for a binomial proportion."""
    if n <= 0:
        return 0.0
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = p + z2 / (2.0 * n)
    halfwidth = z * math.sqrt(p * (1.0 - p) / n + z2 / (4.0 * n * n))
    return max(0.0, (centre - halfwidth) / denom)


def wilson_upper_bound(successes: int, n: int, z: float = 1.96) -> float:
    """Return the Wilson upper 95%-CI bound for a binomial proportion."""
    if n <= 0:
        return 0.0
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = p + z2 / (2.0 * n)
    halfwidth = z * math.sqrt(p * (1.0 - p) / n + z2 / (4.0 * n * n))
    return min(1.0, (centre + halfwidth) / denom)


def wilson_ci_95(successes: int, n: int) -> tuple[float, float]:
    """Return the (low, high) Wilson 95% CI for a binomial proportion."""
    return wilson_lower_bound(successes, n), wilson_upper_bound(successes, n)


def _coerce_eval(x: Any) -> EvalSummary:
    """Accept EvalSummary, dict, or pydantic model and return EvalSummary."""
    if isinstance(x, EvalSummary):
        return x
    if isinstance(x, BaseModel):
        return EvalSummary(**x.model_dump())
    if isinstance(x, dict):
        keys = {"success_rate", "n_trials", "ci_95_low", "ci_95_high", "per_failure_kind"}
        return EvalSummary(**{k: v for k, v in x.items() if k in keys})
    raise TypeError(f"cannot coerce {type(x)!r} into EvalSummary")


def _coerce_settings(x: Any) -> PromoteSettings:
    """Accept PromoteSettings, dict, or attribute-bag and return PromoteSettings."""
    if isinstance(x, PromoteSettings):
        return x
    if isinstance(x, dict):
        keys = {"pr_delta_threshold_pp", "branch_retention_days",
                "n_trials_min", "lora_delta_threshold_pp"}
        return PromoteSettings(**{k: v for k, v in x.items() if k in keys})
    out: dict[str, Any] = {}
    for k in ("pr_delta_threshold_pp", "branch_retention_days",
              "n_trials_min", "lora_delta_threshold_pp"):
        if hasattr(x, k):
            out[k] = getattr(x, k)
    return PromoteSettings(**out)


def should_open_pr(
    eval_now: Any, eval_baseline: Any, settings: Any,
) -> tuple[bool, str]:
    """Return (ok, reason): true iff delta beats threshold and n meets baseline."""
    now = _coerce_eval(eval_now)
    base = _coerce_eval(eval_baseline)
    s = _coerce_settings(settings)
    threshold_pp = float(s.pr_delta_threshold_pp)
    delta_pp = (now.success_rate - base.success_rate) * 100.0
    if now.n_trials < base.n_trials:
        return False, (
            f"n_trials={now.n_trials} < baseline_n={base.n_trials}"
        )
    if delta_pp + 1e-6 < threshold_pp:
        return False, (
            f"delta={delta_pp:.2f}pp < threshold={threshold_pp:.2f}pp"
        )
    return True, f"delta={delta_pp:.2f}pp >= threshold={threshold_pp:.2f}pp"


def should_promote_adapter(
    eval_candidate: Any, eval_baseline: Any, settings: Any,
) -> tuple[bool, str]:
    """A/B promotion gate (§17.4): +Δpp threshold and lower CI > 0."""
    cand = _coerce_eval(eval_candidate)
    base = _coerce_eval(eval_baseline)
    s = _coerce_settings(settings)
    threshold_pp = float(s.lora_delta_threshold_pp)
    delta_pp = (cand.success_rate - base.success_rate) * 100.0
    if cand.n_trials < s.n_trials_min:
        return False, f"n={cand.n_trials} < n_min={s.n_trials_min}"
    if delta_pp + 1e-6 < threshold_pp:
        return False, f"delta={delta_pp:.2f}pp < threshold={threshold_pp:.2f}pp"
    successes = int(round(cand.success_rate * cand.n_trials))
    lower = (cand.ci_95_low if cand.ci_95_low is not None
             else wilson_lower_bound(successes, cand.n_trials))
    if lower <= 0.0:
        return False, f"lower_ci_95={lower:.3f} <= 0"
    if lower <= base.success_rate:
        return False, (
            f"lower_ci_95={lower:.3f} <= baseline_rate={base.success_rate:.3f}"
        )
    return True, (
        f"delta={delta_pp:.2f}pp, lower_ci_95={lower:.3f} > baseline"
    )


def _parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp, tolerating Z-suffixed UTC."""
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def should_reap(
    branch_meta: Any, settings: Any, now: datetime | None = None,
) -> tuple[bool, str]:
    """Return (reap, reason). Reap only if stale AND no open PR AND no keep tag."""
    bm = (branch_meta if isinstance(branch_meta, BranchMeta)
          else BranchMeta(**(branch_meta if isinstance(branch_meta, dict)
                             else {})))
    s = _coerce_settings(settings)
    if bm.keep_tag:
        return False, "keep_tag set"
    if bm.has_open_pr:
        return False, "branch has open PR"
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(
        days=s.branch_retention_days,
    )
    last = _parse_iso(bm.last_commit_iso)
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if last >= cutoff:
        return False, (
            f"last_commit={bm.last_commit_iso} within "
            f"{s.branch_retention_days}-day retention"
        )
    return True, (
        f"stale: last_commit={bm.last_commit_iso} older than "
        f"{s.branch_retention_days} days"
    )


__all__ = [
    "BranchMeta",
    "EvalSummary",
    "PromoteSettings",
    "should_open_pr",
    "should_promote_adapter",
    "should_reap",
    "wilson_ci_95",
    "wilson_lower_bound",
    "wilson_upper_bound",
]
