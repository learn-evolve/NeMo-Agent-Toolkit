"""Edge cases of should_open_pr / should_reap; Wilson reference values."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from harness_evolution.policies import (
    BranchMeta,
    EvalSummary,
    PromoteSettings,
    should_open_pr,
    should_promote_adapter,
    should_reap,
    wilson_ci_95,
    wilson_lower_bound,
)


# -- Wilson interval reference values -------------------------------------


def test_wilson_lower_bound_known_values() -> None:
    """50/100 → ~0.404; 80/100 → ~0.712 (reference Wilson 95%)."""
    assert wilson_lower_bound(50, 100) == pytest.approx(0.404, abs=0.01)
    assert wilson_lower_bound(80, 100) == pytest.approx(0.712, abs=0.01)
    assert wilson_lower_bound(0, 0) == 0.0
    assert wilson_lower_bound(20, 20) > 0.83


def test_wilson_ci_95_pair_orders_correctly() -> None:
    """Low must be <= high; both within [0, 1]."""
    lo, hi = wilson_ci_95(10, 20)
    assert 0.0 <= lo <= hi <= 1.0


# -- should_open_pr --------------------------------------------------------


def test_should_open_pr_just_passes_threshold() -> None:
    """delta of exactly 10pp passes when threshold = 10."""
    base = EvalSummary(success_rate=0.50, n_trials=20)
    cur = EvalSummary(success_rate=0.60, n_trials=20)
    ok, reason = should_open_pr(cur, base, PromoteSettings(pr_delta_threshold_pp=10))
    assert ok is True
    assert "10.00pp" in reason


def test_should_open_pr_just_fails_threshold() -> None:
    """delta of 9.99pp fails when threshold = 10."""
    base = EvalSummary(success_rate=0.50, n_trials=20)
    cur = EvalSummary(success_rate=0.5999, n_trials=20)
    ok, reason = should_open_pr(cur, base, PromoteSettings(pr_delta_threshold_pp=10))
    assert ok is False
    assert "<" in reason


def test_should_open_pr_n_trials_check() -> None:
    """If new run has fewer trials than baseline, refuse."""
    base = EvalSummary(success_rate=0.50, n_trials=20)
    cur = EvalSummary(success_rate=0.99, n_trials=10)
    ok, reason = should_open_pr(cur, base, PromoteSettings(pr_delta_threshold_pp=10))
    assert ok is False
    assert "n_trials" in reason


def test_should_open_pr_accepts_dict_inputs() -> None:
    """dict inputs are coerced into EvalSummary."""
    ok, _ = should_open_pr(
        {"success_rate": 0.7, "n_trials": 20},
        {"success_rate": 0.5, "n_trials": 20},
        {"pr_delta_threshold_pp": 10},
    )
    assert ok is True


# -- should_promote_adapter -----------------------------------------------


def test_should_promote_adapter_respects_threshold_and_ci() -> None:
    """LoRA promotion gate (§17.4): +5pp AND lower CI > baseline upper."""
    base = EvalSummary(success_rate=0.50, n_trials=20)
    cand = EvalSummary(success_rate=0.80, n_trials=20)
    ok, reason = should_promote_adapter(cand, base, PromoteSettings())
    assert ok is True, reason


def test_should_promote_adapter_rejects_low_n() -> None:
    """n < n_trials_min always refuses."""
    base = EvalSummary(success_rate=0.50, n_trials=20)
    cand = EvalSummary(success_rate=0.99, n_trials=5)
    ok, _ = should_promote_adapter(cand, base, PromoteSettings())
    assert ok is False


def test_should_promote_adapter_rejects_within_noise() -> None:
    """small +Δ that doesn't clear baseline upper-CI gets refused."""
    base = EvalSummary(success_rate=0.50, n_trials=20)
    cand = EvalSummary(success_rate=0.55, n_trials=20)  # only +5pp
    ok, _ = should_promote_adapter(cand, base, PromoteSettings())
    # +5pp passes threshold but lower_ci won't clear baseline upper
    assert ok is False


# -- should_reap -----------------------------------------------------------


def _iso(days_ago: int, now: datetime) -> str:
    """Helper: ISO-Z string for N days before `now`."""
    return (now - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_should_reap_old_branch() -> None:
    """A branch older than retention with no PR / keep tag → reap."""
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    bm = BranchMeta(
        name="skill/x/exp-A", last_commit_iso=_iso(30, now),
    )
    ok, reason = should_reap(bm, PromoteSettings(branch_retention_days=14), now=now)
    assert ok is True
    assert "stale" in reason


def test_should_reap_keeps_branch_with_open_pr() -> None:
    """A stale branch attached to an open PR is preserved."""
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    bm = BranchMeta(
        name="skill/x/exp-A", last_commit_iso=_iso(30, now), has_open_pr=True,
    )
    ok, reason = should_reap(bm, PromoteSettings(branch_retention_days=14), now=now)
    assert ok is False
    assert "open PR" in reason


def test_should_reap_keeps_branch_within_retention() -> None:
    """A young branch is never reaped."""
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    bm = BranchMeta(name="skill/x/exp-A", last_commit_iso=_iso(2, now))
    ok, _ = should_reap(bm, PromoteSettings(branch_retention_days=14), now=now)
    assert ok is False


def test_should_reap_honors_keep_tag() -> None:
    """A 'keep' tag wins over staleness."""
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    bm = BranchMeta(
        name="skill/x/exp-A", last_commit_iso=_iso(30, now), keep_tag=True,
    )
    ok, reason = should_reap(bm, PromoteSettings(branch_retention_days=14), now=now)
    assert ok is False
    assert "keep_tag" in reason
