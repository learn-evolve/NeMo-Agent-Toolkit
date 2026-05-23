"""Legacy lessons.jsonl helpers for resident agents."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKILLS_ROOT = Path.home() / "skills"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _path(skill: str) -> Path:
    safe = skill.strip().replace("/", "_")
    return SKILLS_ROOT / safe / "lessons.jsonl"


def recent(skill: str, n: int = 20) -> list[dict[str, Any]]:
    path = _path(skill)
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return list(reversed(rows[-max(0, n) :]))


def append(skill: str, record: dict[str, Any]) -> bool:
    path = _path(skill)
    path.parent.mkdir(parents=True, exist_ok=True)
    trial_id = record.get("trial_id")
    if trial_id:
        for row in recent(skill, n=200):
            if row.get("trial_id") == trial_id:
                return False
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n")
    return True


def recurring_failure_mode(skill: str, window: int = 5) -> str | None:
    rows = recent(skill, n=window)
    modes = [str(row.get("failure_mode") or "") for row in rows]
    modes = [mode for mode in modes if mode]
    if not modes:
        return None
    mode, count = Counter(modes).most_common(1)[0]
    return mode if count / max(1, len(rows)) >= 0.6 else None
