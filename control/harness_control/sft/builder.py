"""SFTBuilder + DPO pair extractor for fast-executor self-fine-tuning (§17.2).

Reads `runs/<exp>/trials/*/llm_traces.jsonl` plus per-attempt outcome records,
joins them, filters to keepers (outcome in {success, near_miss}), and writes a
parquet matching the §39.1.b SFT schema. The same input can be passed to
`build_dpo_pairs` to produce (prompt, chosen, rejected) tuples paired on
(qpos, ee_pose) cosine similarity >= 0.85.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

from harness_control.errors import HarnessError

# Outcomes that count as SFT keepers (§17.2 step 3, §220 near_miss).
KEEPER_OUTCOMES: frozenset[str] = frozenset({"success", "near_miss"})

# Default template tag the executor's prompt builder advertises (§39.1.b).
DEFAULT_TEMPLATE_ID = "worker.v1"

# Cosine-similarity gate for DPO pair matching (§17.2 step 4, planner spec).
DEFAULT_DPO_COSINE_THRESHOLD = 0.85

# Column order for the SFT parquet (matches §39.1.b train.parquet columns).
SFT_COLUMNS: tuple[str, ...] = (
    "template_id",
    "prompt",
    "completion",
    "weight",
    "source_exp_id",
    "source_trial",
    "source_attempt",
    "source_tick",
    "peer_consumed",
    "outcome",
    "strategy",
)


@dataclass
class SFTRow:
    """One row of the §39.1.b SFT parquet (typed mirror of pyarrow schema)."""

    template_id: str
    prompt: str
    completion: str
    weight: float
    source_exp_id: str
    source_trial: int
    source_attempt: int
    source_tick: int
    peer_consumed: bool
    outcome: str
    strategy: str

    def as_dict(self) -> dict[str, Any]:
        """Serialize to a flat dict for parquet ingestion."""
        return {c: getattr(self, c) for c in SFT_COLUMNS}


@dataclass
class DPOPair:
    """A (prompt, chosen, rejected) triple matched on (qpos, ee_pose) sim."""

    prompt: str
    chosen: str
    rejected: str
    cosine: float
    source_exp_id: str
    pos_trial: int
    neg_trial: int
    pos_tick: int
    neg_tick: int

    def as_dict(self) -> dict[str, Any]:
        """Serialize to a flat dict."""
        return {
            "prompt": self.prompt,
            "chosen": self.chosen,
            "rejected": self.rejected,
            "cosine": self.cosine,
            "source_exp_id": self.source_exp_id,
            "pos_trial": self.pos_trial,
            "neg_trial": self.neg_trial,
            "pos_tick": self.pos_tick,
            "neg_tick": self.neg_tick,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _coerce_int(v: Any, default: int = 0) -> int:
    """Best-effort int cast: None and unparseable values become `default`."""
    if v is None:
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _coerce_float(v: Any, default: float = 0.0) -> float:
    """Best-effort float cast: None and unparseable values become `default`."""
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _completion_from_trace(rec: Mapping[str, Any]) -> str:
    """Extract the gold action JSON string from a trace record (action_emitted)."""
    if "completion" in rec and isinstance(rec["completion"], str):
        return rec["completion"]
    action = rec.get("action_emitted") or rec.get("action") or rec.get("response")
    if action is None:
        return ""
    if isinstance(action, str):
        return action
    return json.dumps(action, sort_keys=True, default=str)


def _prompt_from_trace(rec: Mapping[str, Any]) -> str:
    """Extract the prompt string (full or excerpt) from a trace record."""
    for key in ("prompt", "prompt_excerpt", "prompt_full"):
        v = rec.get(key)
        if isinstance(v, str) and v:
            return v
    return ""


def _cosine_sim(a: Sequence[float], b: Sequence[float]) -> float:
    """Plain cosine similarity. Returns 0.0 for zero-norm or mismatched inputs."""
    if not a or not b or len(a) != len(b):
        return 0.0
    num = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        num += float(x) * float(y)
        na += float(x) * float(x)
        nb += float(y) * float(y)
    if na == 0.0 or nb == 0.0:
        return 0.0
    return num / math.sqrt(na * nb)


def _concat_state(rec: Mapping[str, Any]) -> list[float]:
    """Build a flat state vector from qpos + ee_pose for cosine matching."""
    qpos = rec.get("qpos") or []
    ee = rec.get("ee_pose") or []
    out: list[float] = []
    for x in qpos:
        out.append(_coerce_float(x))
    for x in ee:
        out.append(_coerce_float(x))
    return out


# ---------------------------------------------------------------------------
# SFTBuilder
# ---------------------------------------------------------------------------


class SFTBuilder:
    """Build §39.1.b SFT parquet from llm_traces.jsonl + attempt outcomes."""

    def __init__(
        self,
        *,
        template_id: str = DEFAULT_TEMPLATE_ID,
        success_weight: float = 1.0,
        near_miss_weight: float = 0.5,
    ) -> None:
        """Configure default template tag + per-outcome row weights."""
        self.template_id = template_id
        self.success_weight = float(success_weight)
        self.near_miss_weight = float(near_miss_weight)

    # -- public API ----------------------------------------------------------

    def iter_traces(self, traces_path: str | os.PathLike[str]) -> Iterator[dict[str, Any]]:
        """Yield decoded JSONL records from `traces_path` (missing file => empty)."""
        p = Path(traces_path)
        if not p.is_file():
            return
        with p.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as exc:
                    raise HarnessError(f"corrupt trace in {p}: {exc}") from exc

    def build_rows(
        self,
        traces: Iterable[Mapping[str, Any]],
        outcomes: Mapping[tuple[int, int], Mapping[str, Any]] | Iterable[Mapping[str, Any]],
        *,
        exp_id: str = "",
    ) -> list[SFTRow]:
        """Join traces to outcomes, keep success/near_miss, return SFTRow list."""
        outcome_map = self._normalize_outcomes(outcomes)
        rows: list[SFTRow] = []
        for rec in traces:
            trial = _coerce_int(rec["trial"] if "trial" in rec else rec.get("trial_slot"), -1)
            attempt = _coerce_int(rec.get("attempt"), 0)
            key = (trial, attempt)
            outcome = outcome_map.get(key)
            if outcome is None:
                continue
            kind = str(outcome.get("outcome", ""))
            if kind not in KEEPER_OUTCOMES:
                continue
            prompt = _prompt_from_trace(rec)
            completion = _completion_from_trace(rec)
            if not prompt or not completion:
                continue
            weight = self.success_weight if kind == "success" else self.near_miss_weight
            rows.append(
                SFTRow(
                    template_id=str(rec.get("template_id") or self.template_id),
                    prompt=prompt,
                    completion=completion,
                    weight=weight,
                    source_exp_id=str(rec.get("exp_id") or exp_id),
                    source_trial=trial,
                    source_attempt=attempt,
                    source_tick=_coerce_int(rec["tick"] if "tick" in rec else rec.get("seq"), 0),
                    peer_consumed=bool(rec.get("peer_consumed", False)),
                    outcome=kind,
                    strategy=str(outcome.get("strategy") or rec.get("strategy") or ""),
                ),
            )
        return rows

    def write_parquet(
        self,
        rows: Sequence[SFTRow],
        out_path: str | os.PathLike[str],
    ) -> Path:
        """Write `rows` to `out_path` (parent created). Empty rows => empty file."""
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        schema = self._arrow_schema()
        if not rows:
            table = pa.Table.from_pylist([], schema=schema)
        else:
            table = pa.Table.from_pylist([r.as_dict() for r in rows], schema=schema)
        pq.write_table(table, out)
        return out

    def build_from_run(
        self,
        run_dir: str | os.PathLike[str],
        out_path: str | os.PathLike[str],
        *,
        outcomes_per_trial: Mapping[int, Iterable[Mapping[str, Any]]] | None = None,
    ) -> Path:
        """Walk `<run_dir>/trials/*/llm_traces.jsonl`, build rows, write parquet."""
        run = Path(run_dir)
        trials_root = run / "trials"
        all_rows: list[SFTRow] = []
        if trials_root.is_dir():
            for trial_dir in sorted(trials_root.iterdir()):
                if not trial_dir.is_dir():
                    continue
                trace_file = trial_dir / "llm_traces.jsonl"
                trial_slot = _coerce_int(trial_dir.name, -1)
                outs = self._load_trial_outcomes(
                    trial_dir, trial_slot, outcomes_per_trial,
                )
                if not outs:
                    continue
                rows = self.build_rows(
                    self.iter_traces(trace_file),
                    outs,
                    exp_id=run.name,
                )
                all_rows.extend(rows)
        return self.write_parquet(all_rows, out_path)

    # -- DPO -----------------------------------------------------------------

    def build_dpo_pairs(
        self,
        traces: Iterable[Mapping[str, Any]],
        outcomes: Mapping[tuple[int, int], Mapping[str, Any]] | Iterable[Mapping[str, Any]],
        *,
        cosine_threshold: float = DEFAULT_DPO_COSINE_THRESHOLD,
        exp_id: str = "",
    ) -> list[DPOPair]:
        """Pair pos/neg traces on (qpos, ee_pose) cosine >= threshold."""
        outcome_map = self._normalize_outcomes(outcomes)
        pos: list[dict[str, Any]] = []
        neg: list[dict[str, Any]] = []
        for rec in traces:
            trial = _coerce_int(rec["trial"] if "trial" in rec else rec.get("trial_slot"), -1)
            attempt = _coerce_int(rec.get("attempt"), 0)
            key = (trial, attempt)
            outcome = outcome_map.get(key)
            if outcome is None:
                continue
            kind = str(outcome.get("outcome", ""))
            prompt = _prompt_from_trace(rec)
            completion = _completion_from_trace(rec)
            if not prompt or not completion:
                continue
            packed = {
                "rec": rec,
                "trial": trial,
                "tick": _coerce_int(rec["tick"] if "tick" in rec else rec.get("seq"), 0),
                "prompt": prompt,
                "completion": completion,
                "state": _concat_state(rec),
            }
            if kind == "success":
                pos.append(packed)
            elif kind not in KEEPER_OUTCOMES and kind != "":
                # Failures (incl. failure_*, timeout, near_miss-disqualified) → neg.
                neg.append(packed)
        pairs: list[DPOPair] = []
        used_neg: set[int] = set()
        for p in pos:
            best_idx = -1
            best_cos = cosine_threshold
            for idx, n in enumerate(neg):
                if idx in used_neg:
                    continue
                c = _cosine_sim(p["state"], n["state"])
                if c >= best_cos:
                    best_cos = c
                    best_idx = idx
            if best_idx < 0:
                continue
            used_neg.add(best_idx)
            n = neg[best_idx]
            pairs.append(
                DPOPair(
                    prompt=p["prompt"],
                    chosen=p["completion"],
                    rejected=n["completion"],
                    cosine=best_cos,
                    source_exp_id=str(p["rec"].get("exp_id") or exp_id),
                    pos_trial=p["trial"],
                    neg_trial=n["trial"],
                    pos_tick=p["tick"],
                    neg_tick=n["tick"],
                ),
            )
        return pairs

    # -- internals -----------------------------------------------------------

    @staticmethod
    def _arrow_schema() -> pa.Schema:
        """The pyarrow schema for the §39.1.b train.parquet columns."""
        return pa.schema([
            pa.field("template_id", pa.string()),
            pa.field("prompt", pa.string()),
            pa.field("completion", pa.string()),
            pa.field("weight", pa.float64()),
            pa.field("source_exp_id", pa.string()),
            pa.field("source_trial", pa.int64()),
            pa.field("source_attempt", pa.int64()),
            pa.field("source_tick", pa.int64()),
            pa.field("peer_consumed", pa.bool_()),
            pa.field("outcome", pa.string()),
            pa.field("strategy", pa.string()),
        ])

    @staticmethod
    def _normalize_outcomes(
        outcomes: Mapping[tuple[int, int], Mapping[str, Any]] | Iterable[Mapping[str, Any]],
    ) -> dict[tuple[int, int], Mapping[str, Any]]:
        """Accept either a (trial,attempt)->record map or an iterable of records."""
        if isinstance(outcomes, Mapping):
            # Allow keys as 2-tuples or stringified trials → coerce to ints.
            out: dict[tuple[int, int], Mapping[str, Any]] = {}
            for k, v in outcomes.items():
                if isinstance(k, tuple) and len(k) == 2:
                    out[(_coerce_int(k[0], -1), _coerce_int(k[1], 0))] = v
            return out
        out = {}
        for rec in outcomes:
            trial = _coerce_int(rec["trial"] if "trial" in rec else rec.get("trial_slot"), -1)
            attempt = _coerce_int(rec.get("attempt"), 0)
            out[(trial, attempt)] = rec
        return out

    @staticmethod
    def _load_trial_outcomes(
        trial_dir: Path,
        trial_slot: int,
        injected: Mapping[int, Iterable[Mapping[str, Any]]] | None,
    ) -> list[Mapping[str, Any]]:
        """Pull outcomes for one trial: injected mapping wins, else trial.json."""
        if injected is not None and trial_slot in injected:
            return [
                {**rec, "trial": rec.get("trial", trial_slot)}
                for rec in injected[trial_slot]
            ]
        tj = trial_dir / "trial.json"
        if not tj.is_file():
            return []
        try:
            blob = json.loads(tj.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        # trial.json: {"spec": ..., "result": TrialResult}; outcome at result.outcome.
        result = blob.get("result") or {}
        outcome = result.get("outcome")
        if outcome is None:
            return []
        return [{
            "trial": trial_slot,
            "attempt": 0,
            "outcome": outcome,
            "strategy": result.get("strategy", ""),
        }]


__all__ = [
    "DEFAULT_DPO_COSINE_THRESHOLD",
    "DEFAULT_TEMPLATE_ID",
    "DPOPair",
    "KEEPER_OUTCOMES",
    "SFTBuilder",
    "SFTRow",
    "SFT_COLUMNS",
]
