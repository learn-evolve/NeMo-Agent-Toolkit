#!/usr/bin/env python3
"""
oe_gather_context.py — pull recent failure context for `harness oe stuck`.

Scans the top-level runs/ tree and the install state/ tree, picks the most
recent failing trials, and dumps a compact bundle into the destination dir
(typically oe-skills/stuck/context/). The stuck project's initial_program.md
then points Claude at this dir; Claude has Read/Bash/WebSearch tools so it
can drill in further during each iteration.

Outputs (all under --out):
  manifest.json           — index of what was gathered + summary stats
  note.txt                — operator's free-text note (--note), if any
  recent_failures.md      — bulleted list of the last N failing trials
  already_tried.md        — what high-postmortem proposed in prior trials
  narration_tail.txt      — last 200 lines of recent narration
  trials/<id>/trial.json  — full trial.json copy
  trials/<id>/log.jsonl   — last 100 lines of log.jsonl
  trials/<id>/narration.jsonl — last 100 lines of narration.jsonl
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from datetime import datetime


MAX_FAILURES = 5         # how many recent failing trials to bundle in detail
TAIL_LINES = 100         # per-trial sidecar tail
NARRATION_TAIL = 200     # global narration tail


def _tail_lines(path: Path, n: int) -> list[str]:
    if not path.is_file():
        return []
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            return f.readlines()[-n:]
    except OSError:
        return []


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _trial_outcome(trial_dir: Path) -> tuple[str, float, dict]:
    """Return (outcome, closed_ts, full_trial_json)."""
    tj = trial_dir / "trial.json"
    blob = _read_json(tj) or {}
    result = (blob.get("result") or {}) if isinstance(blob, dict) else {}
    outcome = str(result.get("outcome", "unknown"))
    closed = float(blob.get("closed_ts") or blob.get("opened_ts") or 0.0)
    return outcome, closed, blob


def _scan_trials(runs_root: Path) -> list[tuple[Path, str, float, dict]]:
    out: list[tuple[Path, str, float, dict]] = []
    for tj in runs_root.rglob("trial.json"):
        if "oe/" in tj.as_posix() or "openevolve/" in tj.as_posix():
            continue  # skip oe output dirs
        outcome, closed, blob = _trial_outcome(tj.parent)
        out.append((tj.parent, outcome, closed, blob))
    out.sort(key=lambda r: r[2], reverse=True)
    return out


def _bullets_for_failure(td: Path, blob: dict) -> str:
    spec = blob.get("spec") or {}
    result = blob.get("result") or {}
    reason = result.get("reason")
    skill = spec.get("skill") or spec.get("agent") or "unknown"
    trial_id = spec.get("trial_id") or td.name
    exp_id = spec.get("exp_id") or td.parent.name
    ts = blob.get("closed_ts") or blob.get("opened_ts")
    when = (
        datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(ts, (int, float)) and ts > 0
        else "?"
    )
    line = f"- **{exp_id}/{trial_id}** ({when}) — skill=`{skill}` outcome=`{result.get('outcome')}`"
    if reason:
        line += f"; reason=`{reason}`"
    line += f"  \n  path: `{td}`"
    return line


def _proposals_for_trial(td: Path) -> list[str]:
    """Pull whatever high-postmortem stored at this trial dir."""
    out: list[str] = []
    for name in ("proposal.md", "summary.md", "proposal.diff"):
        p = td / name
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")[:4000]
        out.append(f"### {td.name}/{name}\n\n```\n{text.rstrip()}\n```")
    return out


def _gather_narration_tail(harness_root: Path) -> list[str]:
    """Last N lines from any narration sources we can find."""
    candidates = [
        harness_root / "state" / "logs" / "narration.jsonl",
        harness_root / "state" / "logs" / "stack" / "claude-shim.log",
        harness_root / "runs" / "narration.jsonl",
    ]
    lines: list[str] = []
    for c in candidates:
        lines.extend(f"# {c}\n".splitlines(keepends=True))
        lines.extend(_tail_lines(c, NARRATION_TAIL))
    # Cap to NARRATION_TAIL across everything.
    return lines[-NARRATION_TAIL:]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="destination context dir (cleared on entry)")
    ap.add_argument("--harness-root", required=True, help="harness top-level dir ($HARNESS_ROOT)")
    ap.add_argument("--note", default="", help="operator free-text note about what we're stuck on")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    harness_root = Path(args.harness_root)
    runs_root = harness_root / "runs"

    manifest: dict = {
        "gathered_at": datetime.now().astimezone().isoformat(),
        "harness_root": str(harness_root),
        "runs_root": str(runs_root),
        "note": args.note,
        "trials_scanned": 0,
        "failures_bundled": 0,
        "proposals_bundled": 0,
    }

    if args.note:
        (out / "note.txt").write_text(args.note + "\n", encoding="utf-8")

    # ---- recent failures ---------------------------------------------------
    scanned = _scan_trials(runs_root) if runs_root.is_dir() else []
    manifest["trials_scanned"] = len(scanned)
    failures = [r for r in scanned if r[1] != "success"][:MAX_FAILURES]
    manifest["failures_bundled"] = len(failures)

    rf_lines = ["# Recent failing trials\n"]
    if not failures:
        rf_lines.append("_(no failing trials found under `runs/`)_\n")
    for td, _outcome, _ts, blob in failures:
        rf_lines.append(_bullets_for_failure(td, blob))
        rf_lines.append("")
        # copy sidecars
        per_dir = out / "trials" / td.name
        per_dir.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(td / "trial.json", per_dir / "trial.json")
        except OSError:
            pass
        for sidecar in ("log.jsonl", "narration.jsonl", "actions.jsonl", "llm_traces.jsonl"):
            lines = _tail_lines(td / sidecar, TAIL_LINES)
            if lines:
                (per_dir / sidecar).write_text("".join(lines), encoding="utf-8")
    (out / "recent_failures.md").write_text("\n".join(rf_lines), encoding="utf-8")

    # ---- already tried (postmortem proposals) ------------------------------
    at_chunks: list[str] = ["# Already tried (postmortem proposals & summaries)\n"]
    n_props = 0
    for td, *_ in scanned[: MAX_FAILURES * 2]:
        chunks = _proposals_for_trial(td)
        if chunks:
            at_chunks.extend(chunks)
            n_props += len(chunks)
    manifest["proposals_bundled"] = n_props
    if n_props == 0:
        at_chunks.append(
            "_(no proposal.md / summary.md / proposal.diff files found yet — "
            "high-postmortem has not produced proposals for these trials)_\n"
        )
    (out / "already_tried.md").write_text("\n\n".join(at_chunks), encoding="utf-8")

    # ---- narration tail ----------------------------------------------------
    nar_lines = _gather_narration_tail(harness_root)
    (out / "narration_tail.txt").write_text("".join(nar_lines), encoding="utf-8")

    # ---- manifest ----------------------------------------------------------
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )

    print(
        f"gathered: {manifest['trials_scanned']} trials scanned, "
        f"{manifest['failures_bundled']} failures bundled, "
        f"{manifest['proposals_bundled']} proposals included",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
