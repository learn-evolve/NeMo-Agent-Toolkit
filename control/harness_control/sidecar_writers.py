"""Per-trial JSONL sidecar writers (planning §31.1).

One trial dir gets:
    plan_history.jsonl   actions.jsonl   chunks.jsonl   narration.jsonl
    annotations.jsonl    log.jsonl       llm_traces.jsonl

Plus trial.json (TrialSpec + TrialResult). All writers are append-only and
fsync-on-close. No buffering beyond the OS default.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

try:
    from harness_control.errors import HarnessError
except Exception:  # pragma: no cover
    class HarnessError(RuntimeError):
        """Fallback HarnessError used when Spine isn't installed yet."""


# Canonical sidecar filenames (§31.1).
SIDECAR_PLAN_HISTORY = "plan_history.jsonl"
SIDECAR_ACTIONS = "actions.jsonl"
SIDECAR_CHUNKS = "chunks.jsonl"
SIDECAR_NARRATION = "narration.jsonl"
SIDECAR_ANNOTATIONS = "annotations.jsonl"
SIDECAR_LOG = "log.jsonl"
SIDECAR_LLM_TRACES = "llm_traces.jsonl"

ALL_SIDECARS: tuple[str, ...] = (
    SIDECAR_PLAN_HISTORY,
    SIDECAR_ACTIONS,
    SIDECAR_CHUNKS,
    SIDECAR_NARRATION,
    SIDECAR_ANNOTATIONS,
    SIDECAR_LOG,
    SIDECAR_LLM_TRACES,
)


def _iso_now() -> str:
    """UTC ISO 8601 timestamp with millisecond precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
        f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


class JsonlSidecarWriter:
    """Append-only JSONL writer; one file per sidecar, thread-safe writes."""

    def __init__(self, path: Union[str, os.PathLike[str]]) -> None:
        """Open `path` in append mode; parent dirs are created."""
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._fh = open(self.path, "a", encoding="utf-8")

    def write(self, record: dict[str, Any]) -> None:
        """Serialize `record` as a single JSON line."""
        if self._fh is None or self._fh.closed:
            raise HarnessError(f"sidecar {self.path} is closed")
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            self._fh.write(line + "\n")
            self._fh.flush()

    def close(self) -> None:
        """Close and fsync the underlying file."""
        with self._lock:
            if self._fh is not None and not self._fh.closed:
                try:
                    self._fh.flush()
                    os.fsync(self._fh.fileno())
                except OSError:
                    pass
                self._fh.close()

    def __enter__(self) -> "JsonlSidecarWriter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class TrialSidecars:
    """Bundle of all per-trial JSONL writers + the trial.json sink."""

    def __init__(self, trial_dir: Union[str, os.PathLike[str]]) -> None:
        """Create writers under `trial_dir/`; dir is created if missing."""
        self.dir = Path(trial_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.plan_history = JsonlSidecarWriter(self.dir / SIDECAR_PLAN_HISTORY)
        self.actions = JsonlSidecarWriter(self.dir / SIDECAR_ACTIONS)
        self.chunks = JsonlSidecarWriter(self.dir / SIDECAR_CHUNKS)
        self.narration = JsonlSidecarWriter(self.dir / SIDECAR_NARRATION)
        self.annotations = JsonlSidecarWriter(self.dir / SIDECAR_ANNOTATIONS)
        self.log = JsonlSidecarWriter(self.dir / SIDECAR_LOG)
        self.llm_traces = JsonlSidecarWriter(self.dir / SIDECAR_LLM_TRACES)

    # convenience emitters --------------------------------------------------

    def log_event(
        self,
        event: str,
        *,
        level: str = "info",
        comp: str = "trial_runner",
        exp_id: str = "",
        trial_id: str = "",
        data: Optional[dict[str, Any]] = None,
    ) -> None:
        """Append a §8.7-compatible LogEntry to log.jsonl."""
        self.log.write({
            "ts": _iso_now(),
            "level": level,
            "comp": comp,
            "exp_id": exp_id,
            "trial_id": trial_id,
            "event": event,
            "data": data or {},
        })

    def action(self, record: dict[str, Any]) -> None:
        """Append a tick-level action record to actions.jsonl."""
        rec = {"ts": _iso_now(), **record}
        self.actions.write(rec)

    def write_trial_json(self, spec: dict[str, Any], result: dict[str, Any]) -> Path:
        """Write trial.json (TrialSpec + TrialResult) into the trial dir."""
        out = self.dir / "trial.json"
        out.write_text(
            json.dumps({"spec": spec, "result": result}, indent=2, default=str),
            encoding="utf-8",
        )
        return out

    def close(self) -> None:
        """Close every sidecar writer."""
        for w in (
            self.plan_history, self.actions, self.chunks, self.narration,
            self.annotations, self.log, self.llm_traces,
        ):
            try:
                w.close()
            except Exception:
                pass

    def __enter__(self) -> "TrialSidecars":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


__all__ = [
    "JsonlSidecarWriter", "TrialSidecars", "ALL_SIDECARS",
    "SIDECAR_PLAN_HISTORY", "SIDECAR_ACTIONS", "SIDECAR_CHUNKS",
    "SIDECAR_NARRATION", "SIDECAR_ANNOTATIONS", "SIDECAR_LOG",
    "SIDECAR_LLM_TRACES",
]
