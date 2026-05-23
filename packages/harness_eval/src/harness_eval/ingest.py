"""Trial-directory ingestion into NAT ATIF trajectory artifacts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nat.atif.agent import Agent
from nat.atif.final_metrics import FinalMetrics
from nat.atif.observation import Observation
from nat.atif.observation_result import ObservationResult
from nat.atif.step import Step
from nat.atif.trajectory import Trajectory

DEFAULT_OUTPUT_NAME = "atif_trajectory.json"


@dataclass(frozen=True)
class TrialIngestResult:
    """Summary of one trial directory ingestion."""

    trial_dir: Path
    output_path: Path
    trial_id: str
    exp_id: str | None
    jsonl_files: list[Path]
    h5_present: bool
    frame_count: int
    bus_msg_count: int
    step_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "trial_dir": str(self.trial_dir),
            "output_path": str(self.output_path),
            "trial_id": self.trial_id,
            "exp_id": self.exp_id,
            "jsonl_files": [str(path) for path in self.jsonl_files],
            "h5_present": self.h5_present,
            "frame_count": self.frame_count,
            "bus_msg_count": self.bus_msg_count,
            "step_count": self.step_count,
        }


def ingest_trial_dir(trial_dir: Path, *, output_path: Path | None = None) -> TrialIngestResult:
    """Convert a finished harness trial directory into one ATIF JSON file.

    The canonical trial layout is intentionally simple: `episode.h5` plus JSONL
    sidecars. This adapter preserves the raw sidecar records in ATIF step
    `extra` fields so downstream NAT eval tooling can consume the trajectory
    without losing the original wire payloads.
    """

    trial_dir = trial_dir.resolve()
    if not trial_dir.exists() or not trial_dir.is_dir():
        raise FileNotFoundError(f"trial directory not found: {trial_dir}")

    jsonl_files = sorted(path for path in trial_dir.glob("*.jsonl") if path.is_file())
    if not jsonl_files:
        raise FileNotFoundError(f"trial directory has no JSONL sidecars: {trial_dir}")

    output_path = (output_path or trial_dir / DEFAULT_OUTPUT_NAME).resolve()
    records = _read_records(jsonl_files, trial_dir)
    trial_id = _first_value(records, "trial_id") or trial_dir.name
    exp_id = _first_value(records, "exp_id")
    frame_count = _count_frames(trial_dir)
    bus_msg_count = len(records)
    trajectory = _build_trajectory(
        records=records,
        trial_id=trial_id,
        exp_id=exp_id,
        trial_dir=trial_dir,
        frame_count=frame_count,
        h5_present=(trial_dir / "episode.h5").exists(),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(trajectory.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return TrialIngestResult(
        trial_dir=trial_dir,
        output_path=output_path,
        trial_id=trial_id,
        exp_id=exp_id,
        jsonl_files=jsonl_files,
        h5_present=(trial_dir / "episode.h5").exists(),
        frame_count=frame_count,
        bus_msg_count=bus_msg_count,
        step_count=len(trajectory.steps),
    )


def _read_records(jsonl_files: list[Path], trial_dir: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in jsonl_files:
        for line_no, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON in {path}:{line_no}: {exc.msg}") from exc
            if not isinstance(payload, dict):
                raise ValueError(f"expected JSON object in {path}:{line_no}")
            records.append(
                {
                    "sidecar": str(path.relative_to(trial_dir)),
                    "line_no": line_no,
                    "payload": payload,
                }
            )
    return records


def _build_trajectory(
    *,
    records: list[dict[str, Any]],
    trial_id: str,
    exp_id: str | None,
    trial_dir: Path,
    frame_count: int,
    h5_present: bool,
) -> Trajectory:
    steps = [_record_to_step(idx, record) for idx, record in enumerate(records, start=1)]
    return Trajectory(
        trajectory_id=trial_id,
        session_id=exp_id,
        agent=Agent(
            name="learning-harness",
            version="0.2.0",
            extra={"adapter": "harness_eval.ingest", "trial_dir": str(trial_dir)},
        ),
        steps=steps,
        notes="Converted from harness trial JSONL sidecars.",
        final_metrics=FinalMetrics(
            total_steps=len(steps),
            extra={
                "bus_msg_count": len(records),
                "frame_count": frame_count,
                "h5_present": h5_present,
            },
        ),
        extra={
            "trial_id": trial_id,
            "exp_id": exp_id,
            "source_layout": "episode.h5 + JSONL sidecars",
        },
    )


def _record_to_step(step_id: int, record: dict[str, Any]) -> Step:
    payload = record["payload"]
    source = "agent" if payload.get("tier") in {"low", "mid", "high"} else "system"
    message = payload.get("event") or payload.get("kind") or payload.get("channel") or record["sidecar"]
    return Step(
        step_id=step_id,
        timestamp=_timestamp(payload),
        source=source,
        message=str(message),
        observation=Observation(
            results=[
                ObservationResult(
                    content=json.dumps(payload, sort_keys=True, separators=(",", ":")),
                    extra={"sidecar": record["sidecar"], "line_no": record["line_no"]},
                )
            ]
        ),
        extra={
            "trial_id": payload.get("trial_id"),
            "exp_id": payload.get("exp_id"),
            "agent": payload.get("agent"),
            "tier": payload.get("tier"),
        },
    )


def _timestamp(payload: dict[str, Any]) -> str | None:
    ts = payload.get("ts")
    if isinstance(ts, str):
        return ts
    if isinstance(ts, int | float):
        return datetime.fromtimestamp(float(ts), UTC).isoformat().replace("+00:00", "Z")
    return None


def _first_value(records: list[dict[str, Any]], key: str) -> str | None:
    for record in records:
        value = record["payload"].get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _count_frames(trial_dir: Path) -> int:
    extensions = {".jpg", ".jpeg", ".png", ".webp"}
    return sum(1 for path in trial_dir.rglob("*") if path.is_file() and path.suffix.lower() in extensions)
