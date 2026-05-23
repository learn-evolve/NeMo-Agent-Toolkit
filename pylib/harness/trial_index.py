"""trial_index — LLM-parseable per-trial manifest.

Writes `runs/<exp>/trials/<trial>/index.json` summarizing the trial:
metadata (id, skill, outcome, durations), bag info (size, topic count),
HDF5 info, an events digest (head + failures + tail), and HF push state
(populated by the janitor leaf after push+verify).

This is the **tombstone**: even after the janitor deletes heavy files
(bag, h5, full sidecars) the index.json survives so an LLM can audit
what happened without re-fetching from HF.

Layout the LLM sees:

    runs/exp-<id>/trials/<trial-id>/
        index.json           ← THIS FILE (always present; never deleted)
        trial.json           ← original spec + outcome (always present)
        bag.READY            ← bag completion marker (if bag was recorded)
        .hf_pushed           ← push attempted; carries commit URL
        .hf_verified         ← push confirmed by read-back
        bag/                 ← deleted after .hf_verified (size class)
        episode.h5           ← kept on success, deleted on failure
        *.jsonl              ← truncated to head/tail after .hf_verified

Read it with one `json.load`; every field has a stable name.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Optional

# How many JSONL lines to retain in the events digest.
EVENT_HEAD = 5
EVENT_TAIL = 10
EVENT_FAIL_MAX = 10
NARRATION_EXCERPT_CHARS = 800


def _tail_lines(path: Path, n: int) -> list[str]:
    if not path.is_file() or n <= 0:
        return []
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            chunk = min(size, 64 * 1024)
            fh.seek(size - chunk, os.SEEK_SET)
            data = fh.read().decode("utf-8", errors="replace")
        lines = data.splitlines()
        return lines[-n:]
    except OSError:
        return []


def _head_lines(path: Path, n: int) -> list[str]:
    if not path.is_file() or n <= 0:
        return []
    out: list[str] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= n:
                    break
                out.append(line.rstrip("\n"))
    except OSError:
        pass
    return out


def _parse_json(line: str) -> Optional[dict]:
    try:
        v = json.loads(line)
        return v if isinstance(v, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def _events_digest(log_path: Path) -> dict:
    """Head + last failures + tail from evt.log sidecar."""
    head = [_parse_json(line) for line in _head_lines(log_path, EVENT_HEAD)]
    tail = [_parse_json(line) for line in _tail_lines(log_path, EVENT_TAIL)]
    fails: list[dict] = []
    if log_path.is_file():
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    obj = _parse_json(line)
                    if obj is None:
                        continue
                    ev = obj.get("event", "")
                    if "failure" in ev or "rejected" in ev or "invalid" in ev:
                        fails.append(obj)
                        if len(fails) >= EVENT_FAIL_MAX:
                            break
        except OSError:
            pass
    return {
        "head":     [e for e in head if e],
        "failures": fails,
        "tail":     [e for e in tail if e],
    }


def _bag_summary(trial_dir: Path) -> Optional[dict]:
    ready = trial_dir / "bag.READY"
    if not ready.is_file():
        return None
    try:
        return json.loads(ready.read_text())
    except (OSError, json.JSONDecodeError):
        return {"ts": 0, "bag_size_b": 0, "topic_count": 0, "duration_s": 0}


def _h5_info(trial_dir: Path) -> Optional[dict]:
    h5 = trial_dir / "episode.h5"
    if not h5.is_file():
        return None
    try:
        return {"path": "episode.h5", "size_b": h5.stat().st_size}
    except OSError:
        return None


def _narration_excerpt(trial_dir: Path) -> str:
    np = trial_dir / "narration.jsonl"
    if not np.is_file():
        return ""
    try:
        text = np.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[:NARRATION_EXCERPT_CHARS]


def _hf_state(trial_dir: Path) -> dict:
    state: dict = {"pushed": False, "verified": False}
    pushed = trial_dir / ".hf_pushed"
    verified = trial_dir / ".hf_verified"
    if pushed.is_file():
        try:
            state.update(json.loads(pushed.read_text()))
            state["pushed"] = True
        except (OSError, json.JSONDecodeError):
            state["pushed"] = True
    if verified.is_file():
        try:
            state.update(json.loads(verified.read_text()))
            state["verified"] = True
        except (OSError, json.JSONDecodeError):
            state["verified"] = True
    return state


def write_index(trial_dir: Path) -> Path:
    """Compute the index from on-disk artifacts and write index.json. Returns the path.

    Safe to call repeatedly — recomputes from current disk state, so calling after
    HF push + verify picks up the new markers and the index reflects them.
    """
    tj = trial_dir / "trial.json"
    spec: dict = {}
    result: dict = {}
    opened_ts: Optional[float] = None
    closed_ts: Optional[float] = None
    if tj.is_file():
        try:
            d = json.loads(tj.read_text())
            spec   = d.get("spec") or {}
            result = d.get("result") or {}
            opened_ts = d.get("opened_ts")
            closed_ts = d.get("closed_ts")
        except (OSError, json.JSONDecodeError):
            pass

    duration_s = (closed_ts - opened_ts) if (opened_ts and closed_ts) else None

    index = {
        "schema": "trial_index/v1",
        "trial_id":  spec.get("trial_id") or trial_dir.name,
        "exp_id":    spec.get("exp_id"),
        "skill":     spec.get("skill"),
        "opened_ts": opened_ts,
        "closed_ts": closed_ts,
        "duration_s": (round(duration_s, 3) if duration_s is not None else None),
        "outcome":   result.get("outcome"),
        "reason":    result.get("reason"),
        "bag":       _bag_summary(trial_dir),
        "hdf5":      _h5_info(trial_dir),
        "events":    _events_digest(trial_dir / "log.jsonl"),
        "narration_excerpt": _narration_excerpt(trial_dir),
        "hf":        _hf_state(trial_dir),
        "written_ts": time.time(),
    }

    out = trial_dir / "index.json"
    out.write_text(json.dumps(index, indent=2, default=str))
    return out


def find_indexed_trials(runs_root: Path) -> list[Path]:
    """All trial dirs that have an index.json (i.e. ever produced an index)."""
    if not runs_root.is_dir():
        return []
    out: list[Path] = []
    for ix in runs_root.glob("**/trials/*/index.json"):
        out.append(ix.parent)
    return out
