"""Legacy per-skill eval helpers used by agents and _skill_eval."""

from __future__ import annotations

import json
import os
import glob
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

HARNESS_ROOT = Path(os.environ.get("HARNESS_ROOT", Path.home() / ".learning-harness"))


def runs_root() -> Path:
    return HARNESS_ROOT / "runs" / "_skill_eval"


def skill_eval_dir(target: str) -> Path:
    return Path.home() / "skills" / target / "eval"


def load_scenarios(target: str, scenarios_path: str | Path | None = None) -> list[dict[str, Any]]:
    path = Path(scenarios_path) if scenarios_path else skill_eval_dir(target) / "scenarios.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    scenarios = data.get("scenarios") if isinstance(data, dict) else data
    return scenarios if isinstance(scenarios, list) else []


def load_expectations(target: str) -> dict[str, Any]:
    path = skill_eval_dir(target) / "expected.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return data if isinstance(data, dict) else {}


def score(captured: dict[str, Any], expected: dict[str, Any], *, target: str) -> dict[str, Any]:
    records = captured.get("records") or []
    dispatch = captured.get("dispatch") or {}
    reasons: dict[str, list[str]] = {
        "dispatch_ok": [],
        "channels_ok": [],
        "artifacts_ok": [],
        "no_errors_ok": [],
    }

    dispatch_ok = bool(dispatch.get("ok"))
    if not dispatch_ok:
        reasons["dispatch_ok"].append(str(dispatch.get("error") or dispatch.get("exit_code") or "dispatch failed"))

    channels_ok = True
    duration = max(0.001, float(captured.get("capture_window_s") or 1.0))
    for channel_spec in expected.get("channels") or []:
        if not isinstance(channel_spec, dict):
            continue
        name = str(channel_spec.get("name") or "")
        if not name:
            continue
        hits = [row for row in records if row.get("channel") == name]
        required_fields = [str(field) for field in channel_spec.get("payload_must_have") or []]
        if required_fields:
            hits = [
                row
                for row in hits
                if isinstance(row.get("payload"), dict)
                and all(field in row["payload"] for field in required_fields)
            ]
        min_hz = float(channel_spec.get("min_cadence_hz") or 0.0)
        needed = 1 if min_hz <= 0 else max(1, int(min_hz * duration))
        if len(hits) < needed:
            channels_ok = False
            reasons["channels_ok"].append(f"{name}: {len(hits)} < {needed}")

    artifacts_ok = True
    for raw in expected.get("artifacts") or []:
        pattern = str(raw).replace("$HARNESS_ROOT", str(HARNESS_ROOT)).replace("$HOME", str(Path.home()))
        pattern = pattern.replace("<target>", target)
        if not glob.glob(pattern):
            artifacts_ok = False
            reasons["artifacts_ok"].append(f"missing artifact: {raw}")

    no_errors_ok = True
    fail_patterns = expected.get("fail_if_log_contains") or []
    text = json.dumps(captured, default=str)
    for pattern in fail_patterns:
        if str(pattern) in text:
            no_errors_ok = False
            reasons["no_errors_ok"].append(f"log contains {pattern!r}")
    for row in records:
        if row.get("channel") != "evt.log" or not isinstance(row.get("payload"), dict):
            continue
        payload = row["payload"]
        agent = str(payload.get("agent") or payload.get("from") or "")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        level = str(payload.get("level") or data.get("level") or "").lower()
        if agent == target and level == "error":
            no_errors_ok = False
            reasons["no_errors_ok"].append(str(payload.get("event") or "evt.log error"))

    dims = {
        "dispatch_ok": dispatch_ok,
        "channels_ok": channels_ok,
        "artifacts_ok": artifacts_ok,
        "no_errors_ok": no_errors_ok,
    }
    n_ok = sum(1 for ok in dims.values() if ok)
    if not dispatch_ok or n_ok <= 2:
        outcome = "FAIL"
    elif n_ok == 3:
        outcome = "DEGRADED"
    else:
        outcome = "PASS"
    failure_mode = ""
    if outcome != "PASS":
        for key, ok in dims.items():
            if not ok:
                failure_mode = key.removesuffix("_ok")
                break
    return {
        "outcome": outcome,
        "score_0_100": int(round(100 * n_ok / len(dims))),
        "failure_mode": failure_mode,
        "per_dim": dims,
        "reasons": reasons,
    }


def worst_outcome(outcomes: list[str]) -> str:
    rank = {"FAIL": 3, "DEGRADED": 2, "UNKNOWN": 1, "PASS": 0}
    return max((str(o).upper() for o in outcomes), key=lambda o: rank.get(o, 1), default="UNKNOWN")


def aggregate_score(scores: list[int | float]) -> int:
    vals = [float(s) for s in scores if isinstance(s, (int, float))]
    return int(round(sum(vals) / len(vals))) if vals else 0


def lessons_record_from_run(
    *,
    skill: str,
    ts: str,
    outcome: str,
    failure_mode: str,
    score: int,
    summary: str,
) -> dict[str, Any]:
    return {
        "trial_id": f"skill_eval:{skill}:{ts}",
        "ts": ts or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "outcome": str(outcome).upper(),
        "failure_mode": failure_mode,
        "score": score,
        "summary": summary,
        "source": "_skill_eval",
    }


def latest_eval_summary(skill: str) -> dict[str, Any] | None:
    root = runs_root() / skill
    if not root.exists():
        return None
    candidates = sorted(root.glob("*/summary.json"), key=lambda p: p.parent.name, reverse=True)
    if not candidates:
        return None
    return json.loads(candidates[0].read_text(encoding="utf-8"))
