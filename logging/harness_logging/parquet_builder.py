"""Build the §39.1 episodes metadata.parquet from per-attempt trial outputs."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import pyarrow as pa
import pyarrow.parquet as pq

# §39.1.a — exact column order + types.
EPISODES_SCHEMA = pa.schema(
    [
        ("exp_id", pa.string()),
        ("skill", pa.string()),
        ("skill_version", pa.string()),
        ("bot_id", pa.string()),
        ("trial_slot", pa.int64()),
        ("attempt", pa.int64()),
        ("is_canonical", pa.bool_()),
        ("outcome", pa.string()),
        ("outcome_reason", pa.string()),
        ("strategy", pa.string()),
        ("duration_s", pa.float64()),
        ("ticks", pa.int64()),
        ("peer_present", pa.bool_()),
        ("peer_bot_id", pa.string()),
        ("peer_narrations", pa.int64()),
        ("fast_llm_residuals", pa.int64()),
        ("plan_id", pa.string()),
        ("plan_version_count", pa.int64()),
        ("interrupt_count", pa.int64()),
        ("conditions_json", pa.string()),
        ("canonical_h5_path", pa.string()),
        ("sidecars_tar_path", pa.string()),
        ("created_at", pa.timestamp("us", tz="UTC")),
        ("hf_revision", pa.string()),
    ]
)

EPISODES_COLUMNS: tuple[str, ...] = tuple(f.name for f in EPISODES_SCHEMA)


def _parse_ts(v: Any) -> datetime:
    """Coerce ``v`` to a tz-aware UTC ``datetime``."""
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(float(v), tz=timezone.utc)
    if isinstance(v, str):
        # Accept ISO with or without trailing 'Z'.
        s = v.replace("Z", "+00:00") if v.endswith("Z") else v
        return datetime.fromisoformat(s)
    return datetime.now(tz=timezone.utc)


def _coerce_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Coerce a synthetic/loaded row into the parquet schema's dtypes."""
    conditions = row.get("conditions_json")
    if conditions is not None and not isinstance(conditions, str):
        conditions = json.dumps(conditions, separators=(",", ":"))
    out: dict[str, Any] = {
        "exp_id": str(row.get("exp_id", "")),
        "skill": str(row.get("skill", "")),
        "skill_version": str(row.get("skill_version", "")),
        "bot_id": str(row.get("bot_id", "")),
        "trial_slot": int(row.get("trial_slot", 0)),
        "attempt": int(row.get("attempt", 0)),
        "is_canonical": bool(row.get("is_canonical", False)),
        "outcome": str(row.get("outcome", "")),
        "outcome_reason": row.get("outcome_reason"),
        "strategy": str(row.get("strategy", "")),
        "duration_s": float(row.get("duration_s", 0.0)),
        "ticks": int(row.get("ticks", 0)),
        "peer_present": bool(row.get("peer_present", False)),
        "peer_bot_id": row.get("peer_bot_id"),
        "peer_narrations": int(row.get("peer_narrations", 0)),
        "fast_llm_residuals": int(row.get("fast_llm_residuals", 0)),
        "plan_id": str(row.get("plan_id", "")),
        "plan_version_count": int(row.get("plan_version_count", 0)),
        "interrupt_count": int(row.get("interrupt_count", 0)),
        "conditions_json": conditions if conditions is not None else "{}",
        "canonical_h5_path": str(row.get("canonical_h5_path", "")),
        "sidecars_tar_path": str(row.get("sidecars_tar_path", "")),
        "created_at": _parse_ts(row.get("created_at")),
        "hf_revision": str(row.get("hf_revision", "")),
    }
    # Allow nullable string fields to be empty.
    if out["outcome_reason"] is None:
        out["outcome_reason"] = None
    if out["peer_bot_id"] is None:
        out["peer_bot_id"] = None
    return out


def _iter_rows_from_dir(trial_outputs_dir: Path) -> Iterable[dict[str, Any]]:
    """Yield rows from each ``attempt.json`` (or ``*.json``) under the dir."""
    for p in sorted(trial_outputs_dir.rglob("*.json")):
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, Mapping):
                    yield dict(item)
        elif isinstance(payload, Mapping):
            yield dict(payload)


def build_episodes_parquet(
    trial_outputs_dir: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    rows: Optional[Iterable[Mapping[str, Any]]] = None,
) -> Path:
    """Build a metadata.parquet matching §39.1 from per-attempt JSON files.

    Args:
        trial_outputs_dir: Root dir of per-trial JSON dumps.
        output_path: Destination ``.parquet`` file path.
        rows: Optional pre-built rows; if provided, ``trial_outputs_dir`` is ignored.

    Returns:
        Absolute path of the written parquet file.
    """
    source = rows if rows is not None else _iter_rows_from_dir(Path(trial_outputs_dir))
    coerced = [_coerce_row(r) for r in source]
    table = pa.Table.from_pylist(coerced, schema=EPISODES_SCHEMA)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, out)
    return out.resolve()
