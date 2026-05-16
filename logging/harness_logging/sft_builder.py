"""Build the §39.1.b SFT train.parquet from llm_traces + attempt outcomes."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import pyarrow as pa
import pyarrow.parquet as pq

# §39.1.b — train.parquet columns.
SFT_SCHEMA = pa.schema(
    [
        ("template_id", pa.string()),
        ("prompt", pa.string()),
        ("completion", pa.string()),
        ("weight", pa.float64()),
        ("source_exp_id", pa.string()),
        ("source_trial", pa.int64()),
        ("source_attempt", pa.int64()),
        ("source_tick", pa.int64()),
        ("peer_consumed", pa.bool_()),
        ("outcome", pa.string()),
        ("strategy", pa.string()),
    ]
)

SFT_COLUMNS: tuple[str, ...] = tuple(f.name for f in SFT_SCHEMA)

# Only success + near-miss are admitted (§39.1.b note).
ALLOWED_OUTCOMES = {"success", "near_miss"}


def _trace_iter(trace_paths: Iterable[Path]) -> Iterable[dict[str, Any]]:
    """Yield parsed JSON-lines from each ``llm_traces`` file."""
    for p in trace_paths:
        try:
            with open(p, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue


def _coerce_row(row: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    """Return a coerced row or ``None`` if it doesn't qualify."""
    outcome = str(row.get("outcome", "")).lower()
    if outcome not in ALLOWED_OUTCOMES:
        return None
    completion = row.get("completion")
    if completion is not None and not isinstance(completion, str):
        completion = json.dumps(completion, separators=(",", ":"))
    prompt = row.get("prompt")
    if not isinstance(prompt, str) or not isinstance(completion, str):
        return None
    return {
        "template_id": str(row.get("template_id", "worker.v1")),
        "prompt": prompt,
        "completion": completion,
        "weight": float(row.get("weight", 1.0 if outcome == "success" else 0.5)),
        "source_exp_id": str(row.get("source_exp_id", row.get("exp_id", ""))),
        "source_trial": int(row.get("source_trial", row.get("trial_slot", 0))),
        "source_attempt": int(row.get("source_attempt", row.get("attempt", 0))),
        "source_tick": int(row.get("source_tick", row.get("seq", 0))),
        "peer_consumed": bool(row.get("peer_consumed", False)),
        "outcome": outcome,
        "strategy": str(row.get("strategy", "")),
    }


def _pair_traces_with_outcomes(
    traces: Iterable[Mapping[str, Any]],
    outcomes: Mapping[tuple[str, int, int], Mapping[str, Any]],
) -> Iterable[dict[str, Any]]:
    """Join each trace to its (exp_id, trial, attempt) outcome record."""
    for tr in traces:
        key = (
            str(tr.get("source_exp_id") or tr.get("exp_id") or ""),
            int(tr.get("source_trial") or tr.get("trial_slot") or 0),
            int(tr.get("source_attempt") or tr.get("attempt") or 0),
        )
        outcome_row = outcomes.get(key, {})
        merged = dict(tr)
        merged.setdefault("outcome", outcome_row.get("outcome"))
        merged.setdefault("strategy", outcome_row.get("strategy"))
        merged.setdefault("weight", outcome_row.get("weight"))
        yield merged


def build_sft_parquet(
    *,
    traces: Iterable[Mapping[str, Any]],
    outcomes: Optional[Iterable[Mapping[str, Any]]] = None,
    output_path: str | os.PathLike[str],
) -> Path:
    """Assemble train.parquet from in-memory traces + outcomes.

    Args:
        traces: Iterable of dict-shaped LLM trace records (one per tick).
        outcomes: Optional iterable of attempt outcome rows (joined on
            exp_id/trial/attempt). When omitted, traces must already carry
            ``outcome``/``strategy``.
        output_path: Destination ``.parquet`` path.

    Returns:
        Absolute path of the written parquet file.
    """
    outcome_index: dict[tuple[str, int, int], Mapping[str, Any]] = {}
    if outcomes is not None:
        for row in outcomes:
            key = (
                str(row.get("exp_id", "")),
                int(row.get("trial_slot", 0)),
                int(row.get("attempt", 0)),
            )
            outcome_index[key] = row
    rows_src: Iterable[Mapping[str, Any]] = (
        _pair_traces_with_outcomes(traces, outcome_index) if outcome_index else traces
    )
    rows: list[dict[str, Any]] = []
    for r in rows_src:
        coerced = _coerce_row(r)
        if coerced is not None:
            rows.append(coerced)
    table = pa.Table.from_pylist(rows, schema=SFT_SCHEMA)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, out)
    return out.resolve()


def build_sft_parquet_from_files(
    trace_files: Iterable[str | os.PathLike[str]],
    output_path: str | os.PathLike[str],
    *,
    outcomes: Optional[Iterable[Mapping[str, Any]]] = None,
) -> Path:
    """Convenience wrapper to read traces from jsonl files."""
    paths = [Path(p) for p in trace_files]
    return build_sft_parquet(
        traces=list(_trace_iter(paths)), outcomes=outcomes, output_path=output_path
    )
