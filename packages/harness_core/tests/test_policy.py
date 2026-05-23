"""Tests for PolicyDefaults Pydantic round-trip."""

from __future__ import annotations

from harness_core.contracts.policy import PolicyDefaults, load_policy


def test_loads_canonical_policy_defaults() -> None:
    policy: PolicyDefaults = load_policy()
    assert policy.trial.max_attempts >= 1
    assert policy.mid.plan_amend_hz > 0
    assert policy.high.triggers.plan_when_no_plan in (True, False)
    assert policy.executor.amend_schema_ref.startswith("contracts/")
    assert policy.log_stream.episode_root_env
