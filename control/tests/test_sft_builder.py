"""Unit tests for harness_control.sft.builder (SFTBuilder + DPO pairs)."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from harness_control.errors import HarnessError
from harness_control.sft.builder import (
    DEFAULT_DPO_COSINE_THRESHOLD,
    DEFAULT_TEMPLATE_ID,
    KEEPER_OUTCOMES,
    SFT_COLUMNS,
    SFTBuilder,
    SFTRow,
)


# ---------------------------------------------------------------------------
# Fixtures + helpers
# ---------------------------------------------------------------------------


def _make_trace(
    trial: int,
    attempt: int,
    tick: int,
    *,
    prompt: str | None = None,
    action: dict | None = None,
    qpos: list[float] | None = None,
    ee_pose: list[float] | None = None,
    peer_consumed: bool = False,
) -> dict:
    """Build a synthetic llm_traces.jsonl-shaped record."""
    return {
        "trial": trial,
        "attempt": attempt,
        "tick": tick,
        "prompt": prompt if prompt is not None else f"prompt for trial={trial} tick={tick}",
        "action_emitted": action if action is not None else {
            "kind": "joint", "vec": [0.0] * 6, "rationale": "x",
        },
        "qpos": qpos if qpos is not None else [0.0, 0.1, 0.2, 0.3, 0.4, 0.5],
        "ee_pose": ee_pose if ee_pose is not None else [0.5, 0.0, 0.1, 0.0, 0.0, 0.0],
        "peer_consumed": peer_consumed,
    }


def _outcome(trial: int, attempt: int, kind: str, strategy: str = "primary") -> dict:
    """Build a synthetic outcome record (trial, attempt, outcome, strategy)."""
    return {"trial": trial, "attempt": attempt, "outcome": kind, "strategy": strategy}


# ---------------------------------------------------------------------------
# build_rows: outcome filtering
# ---------------------------------------------------------------------------


def test_keeper_outcomes_match_spec() -> None:
    """KEEPER_OUTCOMES is exactly {success, near_miss}."""
    assert KEEPER_OUTCOMES == frozenset({"success", "near_miss"})


def test_only_success_and_near_miss_included() -> None:
    """Failure/timeout traces are dropped; only keepers reach the parquet rows."""
    traces = [
        _make_trace(0, 0, 0),  # success
        _make_trace(1, 0, 0),  # near_miss
        _make_trace(2, 0, 0),  # failure_timeout
        _make_trace(3, 0, 0),  # failure_exception
    ]
    outcomes = [
        _outcome(0, 0, "success"),
        _outcome(1, 0, "near_miss"),
        _outcome(2, 0, "failure_timeout"),
        _outcome(3, 0, "failure_exception"),
    ]
    rows = SFTBuilder().build_rows(traces, outcomes, exp_id="exp-A")
    kinds = sorted(r.outcome for r in rows)
    assert kinds == ["near_miss", "success"]
    assert all(r.source_exp_id == "exp-A" for r in rows)


def test_weights_differ_by_outcome() -> None:
    """Successes get higher weight than near-misses (defaults: 1.0 vs 0.5)."""
    builder = SFTBuilder(success_weight=1.0, near_miss_weight=0.25)
    traces = [_make_trace(0, 0, 0), _make_trace(1, 0, 0)]
    outcomes = [_outcome(0, 0, "success"), _outcome(1, 0, "near_miss")]
    rows = builder.build_rows(traces, outcomes)
    by_kind = {r.outcome: r.weight for r in rows}
    assert by_kind["success"] == 1.0
    assert by_kind["near_miss"] == 0.25


def test_unmatched_trace_dropped() -> None:
    """A trace whose (trial, attempt) has no outcome is silently dropped."""
    traces = [_make_trace(0, 0, 0), _make_trace(99, 0, 0)]
    outcomes = [_outcome(0, 0, "success")]
    rows = SFTBuilder().build_rows(traces, outcomes)
    assert len(rows) == 1
    assert rows[0].source_trial == 0


def test_missing_prompt_or_completion_dropped() -> None:
    """Traces with empty prompt or no usable action are excluded."""
    traces = [
        _make_trace(0, 0, 0, prompt=""),  # empty prompt → drop
        _make_trace(1, 0, 0),              # ok → keep
        {**_make_trace(2, 0, 0), "action_emitted": None, "action": None, "response": None},
    ]
    outcomes = [
        _outcome(0, 0, "success"),
        _outcome(1, 0, "success"),
        _outcome(2, 0, "success"),
    ]
    rows = SFTBuilder().build_rows(traces, outcomes)
    kept_trials = sorted(r.source_trial for r in rows)
    assert kept_trials == [1]


# ---------------------------------------------------------------------------
# parquet write: schema + emptiness
# ---------------------------------------------------------------------------


def test_parquet_has_expected_columns(tmp_path: Path) -> None:
    """write_parquet emits all §39.1.b SFT columns in the right order."""
    builder = SFTBuilder()
    traces = [_make_trace(0, 0, 0)]
    outcomes = [_outcome(0, 0, "success")]
    rows = builder.build_rows(traces, outcomes)
    out = builder.write_parquet(rows, tmp_path / "train.parquet")
    table = pq.read_table(out)
    assert tuple(table.schema.names) == SFT_COLUMNS
    assert table.num_rows == 1
    rec = table.to_pylist()[0]
    assert rec["outcome"] == "success"
    assert rec["template_id"] == DEFAULT_TEMPLATE_ID
    assert rec["weight"] == 1.0


def test_empty_input_produces_empty_parquet(tmp_path: Path) -> None:
    """No keepers → an empty parquet with the right schema still gets written."""
    builder = SFTBuilder()
    out = builder.write_parquet([], tmp_path / "train.parquet")
    assert out.is_file()
    table = pq.read_table(out)
    assert table.num_rows == 0
    assert tuple(table.schema.names) == SFT_COLUMNS


def test_completion_serialized_from_action_emitted() -> None:
    """Dict action_emitted is JSON-encoded; explicit completion field wins if set."""
    t1 = _make_trace(0, 0, 0, action={"kind": "joint", "vec": [1.0]})
    t2 = _make_trace(1, 0, 0)
    t2["completion"] = "RAW-COMPLETION"
    outcomes = [_outcome(0, 0, "success"), _outcome(1, 0, "success")]
    rows = SFTBuilder().build_rows([t1, t2], outcomes)
    by_trial = {r.source_trial: r.completion for r in rows}
    assert json.loads(by_trial[0])["kind"] == "joint"
    assert by_trial[1] == "RAW-COMPLETION"


# ---------------------------------------------------------------------------
# iter_traces + build_from_run
# ---------------------------------------------------------------------------


def test_iter_traces_missing_file_returns_empty(tmp_path: Path) -> None:
    """A missing llm_traces.jsonl yields no records (no error)."""
    out = list(SFTBuilder().iter_traces(tmp_path / "nope.jsonl"))
    assert out == []


def test_iter_traces_corrupt_line_raises(tmp_path: Path) -> None:
    """A malformed JSON line bubbles up as HarnessError."""
    p = tmp_path / "bad.jsonl"
    p.write_text("{}\n{not-json\n", encoding="utf-8")
    with pytest.raises(HarnessError):
        list(SFTBuilder().iter_traces(p))


def test_build_from_run_walks_trial_dirs(tmp_path: Path) -> None:
    """Walk runs/<exp>/trials/*/llm_traces.jsonl + trial.json into parquet."""
    run_dir = tmp_path / "exp-A"
    trials = run_dir / "trials"
    # Trial 0: success keeper
    t0 = trials / "0"
    t0.mkdir(parents=True)
    (t0 / "llm_traces.jsonl").write_text(
        json.dumps(_make_trace(0, 0, 0)) + "\n", encoding="utf-8",
    )
    (t0 / "trial.json").write_text(
        json.dumps({"spec": {}, "result": {"outcome": "success", "strategy": "main"}}),
        encoding="utf-8",
    )
    # Trial 1: failure_timeout → dropped
    t1 = trials / "1"
    t1.mkdir(parents=True)
    (t1 / "llm_traces.jsonl").write_text(
        json.dumps(_make_trace(1, 0, 0)) + "\n", encoding="utf-8",
    )
    (t1 / "trial.json").write_text(
        json.dumps({"spec": {}, "result": {"outcome": "failure_timeout"}}),
        encoding="utf-8",
    )
    out = SFTBuilder().build_from_run(run_dir, tmp_path / "train.parquet")
    table = pq.read_table(out)
    assert table.num_rows == 1
    rec = table.to_pylist()[0]
    assert rec["outcome"] == "success"
    assert rec["strategy"] == "main"
    assert rec["source_exp_id"] == "exp-A"


# ---------------------------------------------------------------------------
# DPO pair extraction
# ---------------------------------------------------------------------------


def test_dpo_pairs_match_on_high_cosine() -> None:
    """A pos/neg pair with parallel state vectors gets paired (cosine == 1.0)."""
    state = [1.0, 0.0, 0.0, 0.5, 0.5, 0.0]
    traces = [
        _make_trace(0, 0, 0, qpos=state[:3], ee_pose=state[3:],
                    action={"kind": "joint", "vec": [1.0]}),
        _make_trace(1, 0, 0, qpos=state[:3], ee_pose=state[3:],
                    action={"kind": "joint", "vec": [-1.0]}),
    ]
    outcomes = [_outcome(0, 0, "success"), _outcome(1, 0, "failure_timeout")]
    pairs = SFTBuilder().build_dpo_pairs(traces, outcomes, exp_id="exp-A")
    assert len(pairs) == 1
    p = pairs[0]
    assert p.cosine == pytest.approx(1.0)
    assert json.loads(p.chosen)["vec"] == [1.0]
    assert json.loads(p.rejected)["vec"] == [-1.0]
    assert p.pos_trial == 0 and p.neg_trial == 1


def test_dpo_pairs_reject_below_threshold() -> None:
    """States with cosine below 0.85 are NOT paired."""
    pos_state = ([1.0, 0.0, 0.0], [0.0, 0.0, 0.0])
    # Orthogonal vector → cosine 0.
    neg_state = ([0.0, 1.0, 0.0], [0.0, 0.0, 0.0])
    traces = [
        _make_trace(0, 0, 0, qpos=pos_state[0], ee_pose=pos_state[1]),
        _make_trace(1, 0, 0, qpos=neg_state[0], ee_pose=neg_state[1]),
    ]
    outcomes = [_outcome(0, 0, "success"), _outcome(1, 0, "failure_timeout")]
    pairs = SFTBuilder().build_dpo_pairs(
        traces, outcomes, cosine_threshold=DEFAULT_DPO_COSINE_THRESHOLD,
    )
    assert pairs == []


def test_dpo_threshold_param_respected() -> None:
    """Lowering the threshold lets a previously-rejected pair through."""
    # Cosine ~ 0.866 between (1,0,0) and (1,1,0)/sqrt(2)? cos = 1/sqrt(2) ≈ 0.707.
    pos_q, neg_q = [1.0, 0.0, 0.0], [1.0, 1.0, 0.0]
    traces = [
        _make_trace(0, 0, 0, qpos=pos_q, ee_pose=[0.0]),
        _make_trace(1, 0, 0, qpos=neg_q, ee_pose=[0.0]),
    ]
    outcomes = [_outcome(0, 0, "success"), _outcome(1, 0, "failure_timeout")]
    # Default 0.85 → no pair.
    assert SFTBuilder().build_dpo_pairs(traces, outcomes) == []
    # Lower threshold to 0.5 → pair.
    pairs = SFTBuilder().build_dpo_pairs(traces, outcomes, cosine_threshold=0.5)
    assert len(pairs) == 1
    assert pairs[0].cosine > 0.5


def test_dpo_pair_neg_consumed_once() -> None:
    """A negative trace is paired to at most one positive (greedy best-match)."""
    state = [1.0, 0.0, 0.0]
    traces = [
        _make_trace(0, 0, 0, qpos=state, ee_pose=[0.0]),
        _make_trace(1, 0, 0, qpos=state, ee_pose=[0.0]),
        _make_trace(2, 0, 0, qpos=state, ee_pose=[0.0]),
    ]
    outcomes = [
        _outcome(0, 0, "success"),
        _outcome(1, 0, "success"),
        _outcome(2, 0, "failure_timeout"),
    ]
    pairs = SFTBuilder().build_dpo_pairs(traces, outcomes)
    assert len(pairs) == 1  # only one neg trace → at most one pair


def test_dpo_empty_inputs() -> None:
    """Empty traces/outcomes → empty DPO pair list."""
    assert SFTBuilder().build_dpo_pairs([], []) == []
