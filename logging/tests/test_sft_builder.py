"""SFT builder — produces (prompt, completion, weight) rows for keepers only."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq

from harness_logging.sft_builder import SFT_COLUMNS, build_sft_parquet


def _trace(seq: int, outcome: str = "success") -> dict:
    """A synthetic LLM trace + outcome tag."""
    return {
        "template_id": "worker.v1",
        "prompt": f"obs={seq}",
        "completion": json.dumps({"action": "move", "vec": [seq, 0]}),
        "weight": 1.0,
        "source_exp_id": "exp-1",
        "source_trial": 0,
        "source_attempt": 0,
        "source_tick": seq,
        "peer_consumed": False,
        "outcome": outcome,
        "strategy": "default",
    }


def test_only_success_and_near_miss_admitted(tmp_path: Path) -> None:
    """Failure / timeout traces are filtered out (§39.1.b note)."""
    traces = [
        _trace(0, "success"),
        _trace(1, "near_miss"),
        _trace(2, "failure_grasp"),
        _trace(3, "timeout"),
        _trace(4, "success"),
    ]
    out = build_sft_parquet(traces=traces, output_path=tmp_path / "train.parquet")
    table = pq.read_table(out)
    assert table.num_rows == 3
    outcomes = set(table.column("outcome").to_pylist())
    assert outcomes <= {"success", "near_miss"}


def test_columns_match_planning_spec(tmp_path: Path) -> None:
    """All §39.1.b columns are present, in the documented order."""
    out = build_sft_parquet(
        traces=[_trace(0)], output_path=tmp_path / "train.parquet"
    )
    table = pq.read_table(out)
    assert tuple(table.column_names) == SFT_COLUMNS


def test_join_traces_with_outcomes(tmp_path: Path) -> None:
    """Outcome metadata is joined onto traces lacking it."""
    bare_trace = {
        "template_id": "worker.v1",
        "prompt": "obs",
        "completion": "{\"a\": 1}",
        "exp_id": "exp-1",
        "trial_slot": 0,
        "attempt": 0,
        "source_tick": 0,
    }
    outcomes = [
        {"exp_id": "exp-1", "trial_slot": 0, "attempt": 0, "outcome": "success", "strategy": "default", "weight": 0.9}
    ]
    out = build_sft_parquet(
        traces=[bare_trace], outcomes=outcomes, output_path=tmp_path / "train.parquet"
    )
    table = pq.read_table(out)
    assert table.num_rows == 1
    row = {c: table.column(c)[0].as_py() for c in table.column_names}
    assert row["outcome"] == "success"
    assert row["weight"] == 0.9
    assert row["prompt"] == "obs"


def test_empty_input_writes_empty_parquet(tmp_path: Path) -> None:
    """Zero-row parquet is still valid and has the right schema."""
    out = build_sft_parquet(traces=[], output_path=tmp_path / "train.parquet")
    table = pq.read_table(out)
    assert table.num_rows == 0
    assert tuple(table.column_names) == SFT_COLUMNS
