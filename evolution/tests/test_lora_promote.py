"""LoraPromoter: promotion threshold respected; rollback restores prior pointer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

import pytest

from harness_evolution.lora_promote import AdapterPointer, LoraPromoter
from harness_evolution.policies import PromoteSettings


class _SeededRunner:
    """Trial runner that replays a baked outcome list."""

    def __init__(self, outcomes: list[str]) -> None:
        """Initialise with outcome list (success / failure_*)."""
        self._iter: Iterator[str] = iter(outcomes)

    def run(self, spec: dict[str, Any]) -> dict[str, Any]:
        """Return a TrialResult-shaped dict drawn from the seeded outcomes."""
        return {"trial_id": spec.get("trial_id", "?"),
                "outcome": next(self._iter), "duration_s": 1.0}


def _factory(
    cand_outcomes: list[str], base_outcomes: list[str], cand_adapter: str,
):
    """Build a (skill, adapter) → runner factory that maps cand vs baseline."""
    cand = _SeededRunner(cand_outcomes)
    base = _SeededRunner(base_outcomes)

    def factory(_skill: str, adapter: str) -> _SeededRunner:
        """Return the candidate or baseline seeded runner based on adapter id."""
        return cand if adapter == cand_adapter else base

    return factory


def test_ab_promote_promotes_clear_winner(tmp_path: Path) -> None:
    """Candidate wins 18/20 vs baseline 8/20 → promoted."""
    cand_outcomes = ["success"] * 18 + ["failure_timeout"] * 2
    base_outcomes = ["success"] * 8 + ["failure_timeout"] * 12
    promoter = LoraPromoter(
        _factory(cand_outcomes, base_outcomes, cand_adapter="cand-v2"),
        state_dir=tmp_path,
    )
    result = promoter.ab_promote("pick_socks", "cand-v2", "prod-v1", n_trials=20)
    assert result.promoted is True, result.reason
    assert result.candidate_eval.success_rate == pytest.approx(0.9)
    assert result.baseline_eval.success_rate == pytest.approx(0.4)
    pointer = json.loads(Path(result.pointer_path).read_text())
    assert pointer["active_adapter"] == "cand-v2"
    assert pointer["version"] == 1


def test_ab_promote_refuses_close_call(tmp_path: Path) -> None:
    """Only +5pp with overlapping CIs → refuse promotion."""
    cand_outcomes = ["success"] * 11 + ["failure_timeout"] * 9   # 0.55
    base_outcomes = ["success"] * 10 + ["failure_timeout"] * 10  # 0.50
    promoter = LoraPromoter(
        _factory(cand_outcomes, base_outcomes, cand_adapter="cand-vN"),
        state_dir=tmp_path,
    )
    result = promoter.ab_promote("pick_socks", "cand-vN", "prod", n_trials=20)
    assert result.promoted is False
    # no pointer file was written
    assert not Path(result.pointer_path).exists()


def test_ab_promote_rejects_too_few_trials(tmp_path: Path) -> None:
    """n_trials < n_trials_min must raise."""
    promoter = LoraPromoter(
        _factory([], [], cand_adapter="cand"), state_dir=tmp_path,
        settings=PromoteSettings(n_trials_min=20),
    )
    with pytest.raises(Exception):
        promoter.ab_promote("x", "cand", "base", n_trials=5)


def test_rollback_restores_previous_version(tmp_path: Path) -> None:
    """After two promotes, rollback to v1 restores the v1 pointer."""
    # seed v1 promotion
    cand1 = ["success"] * 18 + ["failure_timeout"] * 2
    base = ["success"] * 8 + ["failure_timeout"] * 12
    promoter1 = LoraPromoter(
        _factory(cand1, base, cand_adapter="cand-v2"), state_dir=tmp_path,
    )
    r1 = promoter1.ab_promote("pick_socks", "cand-v2", "prod-v1", n_trials=20)
    assert r1.promoted is True

    # seed v2 promotion (different adapter id)
    cand2 = ["success"] * 19 + ["failure_timeout"]
    base2 = ["success"] * 9 + ["failure_timeout"] * 11
    promoter2 = LoraPromoter(
        _factory(cand2, base2, cand_adapter="cand-v3"), state_dir=tmp_path,
    )
    r2 = promoter2.ab_promote("pick_socks", "cand-v3", "cand-v2", n_trials=20)
    assert r2.promoted is True, r2.reason
    assert r2.new_version == 2

    # rollback to v1
    restored = promoter2.rollback("pick_socks", version=1)
    assert isinstance(restored, AdapterPointer)
    assert restored.active_adapter == "cand-v2"
    assert restored.version == 1
    # current pointer reflects the rollback
    cur = promoter2.read_pointer("pick_socks")
    assert cur is not None
    assert cur.active_adapter == "cand-v2"


def test_rollback_raises_when_no_pointer(tmp_path: Path) -> None:
    """rollback() with no pointer file must raise."""
    promoter = LoraPromoter(
        _factory([], [], cand_adapter="x"), state_dir=tmp_path,
    )
    with pytest.raises(Exception):
        promoter.rollback("never_promoted", version=1)
