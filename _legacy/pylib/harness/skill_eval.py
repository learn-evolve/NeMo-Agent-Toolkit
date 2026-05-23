"""harness.skill_eval — shared helpers for per-skill evaluation.

This module backs both the runnable `~/skills/_skill_eval/skill.py`
evaluator and the `harness skill-eval` CLI driver. It owns four small
pieces of vocabulary so the two callers stay in sync:

  - `load_scenarios(skill_name)`     — read `eval/scenarios.yaml`
  - `load_expectations(skill_name)`  — read `eval/expected.yaml`
  - `score(captured, expected)`      — deterministic rule-based scoring
  - `lessons_record_from_run(...)`   — construct the JSONL record we
    append to `~/skills/<target>/lessons.jsonl` after a run completes

Everything else (scenario execution, bus capture, frame copy, report
rendering) is in `_skill_eval/skill.py` — this module stays free of any
runtime side-effects so it's safe to import from agents, tests, and the
harness CLI.

Schema reference: `~/skills/_skill_eval/EVAL_TEMPLATE.md`.

Constraints:
  - stdlib + PyYAML only (matches the rest of `harness.*`)
  - never raises on missing files; returns sentinel empty structures so
    the caller can inspect + proceed
  - all path resolution honours `HARNESS_SKILLS_ROOT` / `HARNESS_ROOT`
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional


# ---------------------------------------------------------------- paths ----


def _skills_root() -> Path:
    return Path(os.environ.get("HARNESS_SKILLS_ROOT") or (Path.home() / "skills"))


def _harness_root() -> Path:
    return Path(
        os.environ.get("HARNESS_ROOT") or (Path.home() / ".learning-harness")
    )


def runs_root() -> Path:
    """The base output directory for per-skill eval runs.

    Honours `HARNESS_RUNS_ROOT` so a test harness can redirect it.
    """
    base = Path(
        os.environ.get("HARNESS_RUNS_ROOT") or (_harness_root() / "runs")
    )
    return base / "_skill_eval"


def skill_eval_dir(skill_name: str) -> Path:
    """Return `~/skills/<name>/eval/`."""
    return _skills_root() / skill_name / "eval"


# ---------------------------------------------------------------- yaml -----


def _load_yaml(path: Path) -> dict:
    """Safe-load `path`. Missing-or-unreadable → empty dict.

    We never raise from a loader — callers always check the return shape.
    """
    if not path.is_file():
        return {}
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        obj = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return {}
    if not isinstance(obj, dict):
        return {}
    return obj


def load_scenarios(skill_name: str,
                   override_path: Optional[Path] = None) -> list[dict]:
    """Load the scenarios list for `skill_name`.

    Returns `[]` on any error — the caller should treat that as
    "skill has no eval/ directory" rather than blow up.

    `override_path` lets `--scenarios <file>` point at any YAML; the
    contents must still follow the `{scenarios: [...]}` schema.
    """
    if override_path is not None:
        data = _load_yaml(Path(override_path))
    else:
        data = _load_yaml(skill_eval_dir(skill_name) / "scenarios.yaml")
    scen = data.get("scenarios")
    if not isinstance(scen, list):
        return []
    # Drop entries that don't carry a name — scoring is keyed by name.
    return [s for s in scen if isinstance(s, dict) and s.get("name")]


def load_expectations(skill_name: str,
                      override_path: Optional[Path] = None) -> dict:
    """Load the expectations contract for `skill_name`.

    Returns a fully-formed dict with sensible defaults so the scoring
    function never has to short-circuit on missing keys.
    """
    if override_path is not None:
        data = _load_yaml(Path(override_path))
    else:
        data = _load_yaml(skill_eval_dir(skill_name) / "expected.yaml")
    return {
        "channels":        list(data.get("channels") or []),
        "artifacts":       list(data.get("artifacts") or []),
        "lessons_record":  dict(data.get("lessons_record") or {}),
        "per_scenario":    dict(data.get("per_scenario") or {}),
    }


# ---------------------------------------------------------------- score ----


def _payload_has_keys(payload: Any, keys: Iterable[str]) -> bool:
    if not isinstance(payload, Mapping):
        return False
    return all(k in payload for k in keys)


def _channel_cadence_ok(records: list[dict],
                        channel: str,
                        min_hz: float,
                        window_s: float) -> bool:
    """Return True iff `channel` met the cadence requirement.

    `min_hz == 0` means "at least one message". Any positive `min_hz`
    requires `count >= floor(min_hz * window_s)`.
    """
    msgs = [r for r in records if r.get("channel") == channel]
    if not msgs:
        return False
    if min_hz <= 0:
        return True
    # Wall-clock window is what the caller observed for, not the span of
    # actual messages — we want to detect a slow publisher even if it
    # happened to deliver one final message late.
    need = max(1, int(min_hz * max(window_s, 0.001)))
    return len(msgs) >= need


def _channels_ok(records: list[dict],
                 channels_spec: list[dict],
                 window_s: float) -> tuple[bool, list[str]]:
    """Return (overall_ok, list_of_missing_channel_names)."""
    if not channels_spec:
        return True, []
    missing: list[str] = []
    for ch in channels_spec:
        name = str(ch.get("name") or "")
        if not name:
            continue
        min_hz = float(ch.get("min_cadence_hz") or 0.0)
        must = list(ch.get("payload_must_have") or [])
        if not _channel_cadence_ok(records, name, min_hz, window_s):
            missing.append(f"{name}:cadence")
            continue
        if must:
            payloads = [r.get("payload") for r in records
                        if r.get("channel") == name]
            if not any(_payload_has_keys(p, must) for p in payloads):
                missing.append(f"{name}:missing-fields({','.join(must)})")
    return (len(missing) == 0), missing


def _artifacts_ok(artifact_globs: list[str]) -> tuple[bool, list[str]]:
    """Return (overall_ok, list_of_globs_that_matched_nothing)."""
    if not artifact_globs:
        return True, []
    missing: list[str] = []
    for raw in artifact_globs:
        s = os.path.expandvars(os.path.expanduser(str(raw)))
        # Resolve relative globs against $HARNESS_ROOT so the YAML can
        # stay portable.
        p = Path(s)
        if not p.is_absolute():
            p = _harness_root() / s
        # `pathlib.Path.glob` doesn't understand absolute patterns, so
        # split into anchor + pattern manually.
        try:
            if any(ch in s for ch in "*?["):
                # Use the parent that exists as the anchor.
                parts = list(p.parts)
                anchor = Path(parts[0])
                for part in parts[1:]:
                    if any(ch in part for ch in "*?["):
                        pattern = "/".join(parts[parts.index(part):])
                        break
                    anchor = anchor / part
                matches = list(anchor.glob(pattern))
            else:
                matches = [p] if p.exists() else []
        except (OSError, ValueError):
            matches = []
        if not matches:
            missing.append(s)
    return (len(missing) == 0), missing


def _no_errors_ok(records: list[dict], target: str) -> tuple[bool, list[str]]:
    """Return (no-errors, list_of_offending_event_strs)."""
    offenders: list[str] = []
    for r in records:
        if r.get("channel") != "evt.log":
            continue
        payload = r.get("payload")
        if not isinstance(payload, Mapping):
            continue
        level = str(payload.get("level") or "").lower()
        frm = str(payload.get("from") or payload.get("agent") or "")
        if level == "error" and (frm == target or frm.endswith(f"/{target}")):
            offenders.append(
                f"evt.log level=error from={frm} "
                f"event={payload.get('event')!r}"
            )
    return (len(offenders) == 0), offenders


def score_scenario(captured: dict,
                   expected: dict,
                   *,
                   target: str = "") -> dict:
    """Score one scenario's capture against the expectations.

    `captured` must include at least:
      - `records`: list of bus records (dicts with `channel` + `payload`)
      - `dispatch`: dict with `exit_code` (int) — None means "bus_emit/none"
      - `capture_window_s`: float
      - `scenario_name`: str

    `expected` is the dict returned by `load_expectations()`, optionally
    overlaid with the per-scenario subkey already merged by the caller.

    Returns a dict shaped:
        {
          "outcome":     "PASS|DEGRADED|FAIL",
          "score_0_100": int,
          "failure_mode": "<tag>",
          "per_dim": {
            "dispatch_ok":  bool,
            "channels_ok":  bool,
            "artifacts_ok": bool,
            "no_errors_ok": bool,
          },
          "reasons": {<dim>: <list of strs explaining FAIL>}
        }
    """
    records = list(captured.get("records") or [])
    window_s = float(captured.get("capture_window_s") or 0.0)
    dispatch = dict(captured.get("dispatch") or {})
    exit_code = dispatch.get("exit_code")

    # dispatch_ok: None (bus_emit/none mode) is treated as success; an
    # explicit nonzero exit is a hard failure.
    if exit_code is None:
        dispatch_ok = bool(dispatch.get("ok", True))
    else:
        dispatch_ok = (int(exit_code) == 0)

    channels_ok, missing_ch = _channels_ok(
        records, list(expected.get("channels") or []), window_s
    )
    artifacts_ok, missing_artifacts = _artifacts_ok(
        list(expected.get("artifacts") or [])
    )
    no_errors_ok, error_offenders = _no_errors_ok(records, target)

    per_dim = {
        "dispatch_ok":  bool(dispatch_ok),
        "channels_ok":  bool(channels_ok),
        "artifacts_ok": bool(artifacts_ok),
        "no_errors_ok": bool(no_errors_ok),
    }
    reasons = {
        "dispatch_ok":  [] if dispatch_ok else [
            f"exit_code={exit_code!r}",
            *(dispatch.get("stderr_tail") or []),
        ],
        "channels_ok":  missing_ch,
        "artifacts_ok": missing_artifacts,
        "no_errors_ok": error_offenders,
    }

    n_true = sum(1 for v in per_dim.values() if v)
    score_0_100 = int(round(100.0 * n_true / 4.0))

    if n_true == 4:
        outcome = "PASS"
    elif n_true == 3 and per_dim["dispatch_ok"]:
        outcome = "DEGRADED"
    else:
        outcome = "FAIL"

    # Failure-mode tag — pick the most informative dim that failed.
    if outcome == "PASS":
        failure_mode = ""
    elif not per_dim["dispatch_ok"]:
        failure_mode = "dispatch_nonzero_exit"
    elif not per_dim["channels_ok"]:
        failure_mode = "channels_missing"
    elif not per_dim["artifacts_ok"]:
        failure_mode = "artifact_missing"
    elif not per_dim["no_errors_ok"]:
        failure_mode = "skill_emitted_error"
    else:  # pragma: no cover — exhaustive above
        failure_mode = "unknown"

    return {
        "outcome":      outcome,
        "score_0_100":  score_0_100,
        "failure_mode": failure_mode,
        "per_dim":      per_dim,
        "reasons":      reasons,
    }


def score(captured: dict, expected: dict, *, target: str = "") -> dict:
    """Public entry point — score one scenario.

    Thin wrapper kept so callers can rename the internal scorer later
    without touching their imports. Matches the spec's `score()` API.
    """
    return score_scenario(captured, expected, target=target)


# ----------------------------------------------------- aggregation helpers -


_OUTCOME_ORDER = {"PASS": 0, "DEGRADED": 1, "FAIL": 2}


def worst_outcome(outcomes: Iterable[str]) -> str:
    """Return the worst outcome (FAIL > DEGRADED > PASS). Empty → PASS."""
    seen = [o for o in outcomes if o in _OUTCOME_ORDER]
    if not seen:
        return "PASS"
    return max(seen, key=_OUTCOME_ORDER.__getitem__)


def aggregate_score(scores: Iterable[int]) -> int:
    """Mean of per-scenario scores, rounded; empty → 0."""
    vals = [int(s) for s in scores]
    if not vals:
        return 0
    return int(round(sum(vals) / len(vals)))


# -------------------------------------------------- lessons.jsonl record ---


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lessons_record_from_run(skill: str,
                            ts: str,
                            outcome: str,
                            failure_mode: str,
                            score: int,
                            summary: str) -> dict:
    """Build the lessons.jsonl record this evaluator appends after a run.

    Matches the schema documented in `harness.lessons` so the
    high-skill-author and mid-corrector can consume our records the
    same way they consume post-mortem records.

    `proposal_kind` is hard-coded to `"none"` here — _skill_eval just
    produces evaluation data; proposals are owned by the higher tier.
    """
    return {
        "trial_id":      f"skill-eval-{ts}",
        "ts":            _now_iso(),
        "outcome":       outcome,
        "failure_mode":  failure_mode or "",
        "summary":       summary,
        "proposal_kind": "none",
        "proposal_name": None,
        "score":         int(score) if score is not None else None,
        "model":         "_skill_eval",
    }


# -------------------------------------------------- latest summary lookup -


_TS_FMT = "%Y%m%dT%H%M%SZ"


def latest_eval_summary(skill: str) -> Optional[dict]:
    """Return the most recent parsed `summary.json` for `skill`, or None.

    Searches `runs/_skill_eval/<skill>/<ts>/summary.json`, considering only
    runs whose `<ts>` directory name parses as a UTC timestamp newer than
    7 days ago. Returns the JSON-decoded dict; on any parse / IO error the
    individual candidate is skipped so a corrupt run can't shadow a good
    older one. Never raises.
    """
    if not skill:
        return None
    skill_dir = runs_root() / skill
    if not skill_dir.is_dir():
        return None
    now = datetime.now(timezone.utc)
    candidates: list[tuple[datetime, Path]] = []
    try:
        entries = list(skill_dir.iterdir())
    except OSError:
        return None
    for child in entries:
        if not child.is_dir():
            continue
        try:
            ts_dt = datetime.strptime(child.name, _TS_FMT).replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            continue
        if (now - ts_dt).total_seconds() > 7 * 24 * 3600:
            continue
        summary = child / "summary.json"
        if not summary.is_file():
            continue
        candidates.append((ts_dt, summary))
    if not candidates:
        return None
    # Newest first; on parse error, fall through to the next-newest.
    candidates.sort(key=lambda t: t[0], reverse=True)
    for _, path in candidates:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
    return None


__all__ = [
    "load_scenarios",
    "load_expectations",
    "score",
    "score_scenario",
    "worst_outcome",
    "aggregate_score",
    "lessons_record_from_run",
    "latest_eval_summary",
    "runs_root",
    "skill_eval_dir",
]
