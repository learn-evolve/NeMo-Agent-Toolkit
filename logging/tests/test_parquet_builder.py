"""Episodes parquet builder — every §39.1 column present with correct dtypes."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from harness_logging.parquet_builder import (
    EPISODES_COLUMNS,
    EPISODES_SCHEMA,
    build_episodes_parquet,
)


def _synthetic_row(i: int) -> dict:
    """Build one §39.1.a-conformant row."""
    return {
        "exp_id": f"exp-{i:03d}",
        "skill": "pick_socks",
        "skill_version": "abc1234",
        "bot_id": "bot-1",
        "trial_slot": i,
        "attempt": 0,
        "is_canonical": i % 2 == 0,
        "outcome": "success" if i % 2 == 0 else "failure_grasp",
        "outcome_reason": None if i % 2 == 0 else "slipped",
        "strategy": "default",
        "duration_s": 3.5 + i,
        "ticks": 35 + i,
        "peer_present": False,
        "peer_bot_id": None,
        "peer_narrations": 0,
        "fast_llm_residuals": 2,
        "plan_id": "01JCABC",
        "plan_version_count": 1,
        "interrupt_count": 0,
        "conditions_json": {"lighting": "bright"},
        "canonical_h5_path": f"runs/exp-{i:03d}/canonical.h5",
        "sidecars_tar_path": f"runs/exp-{i:03d}/sidecars.tar.gz",
        "created_at": datetime(2026, 5, 16, 20, 0, i, tzinfo=timezone.utc),
        "hf_revision": "rev-1",
    }


def test_builder_from_rows(tmp_path: Path) -> None:
    """Building from in-memory rows produces every column with the right dtype."""
    out = tmp_path / "metadata.parquet"
    rows = [_synthetic_row(i) for i in range(4)]
    written = build_episodes_parquet(tmp_path, out, rows=rows)
    assert written.exists()
    table = pq.read_table(written)
    # Every §39.1.a column present, exact order.
    assert tuple(table.column_names) == EPISODES_COLUMNS
    # Dtypes match the schema exactly.
    for f_actual, f_expected in zip(table.schema, EPISODES_SCHEMA):
        assert f_actual.name == f_expected.name
        assert f_actual.type == f_expected.type, f"{f_actual.name} {f_actual.type} != {f_expected.type}"
    # Row count correct.
    assert table.num_rows == 4


def test_builder_from_directory(tmp_path: Path) -> None:
    """Builder reads per-attempt JSON files under the trial outputs dir."""
    trial_dir = tmp_path / "outputs"
    trial_dir.mkdir()
    for i in range(3):
        row = _synthetic_row(i)
        row["created_at"] = row["created_at"].isoformat()
        (trial_dir / f"attempt-{i}.json").write_text(json.dumps(row), encoding="utf-8")
    out = tmp_path / "metadata.parquet"
    build_episodes_parquet(trial_dir, out)
    table = pq.read_table(out)
    assert table.num_rows == 3
    assert "outcome" in table.column_names


def test_conditions_serialised_as_string(tmp_path: Path) -> None:
    """`conditions_json` is always a string (dict gets json-encoded)."""
    out = tmp_path / "metadata.parquet"
    row = _synthetic_row(0)
    row["conditions_json"] = {"k": 1}
    build_episodes_parquet(tmp_path, out, rows=[row])
    table = pq.read_table(out)
    cell = table.column("conditions_json")[0].as_py()
    assert isinstance(cell, str)
    assert json.loads(cell) == {"k": 1}
