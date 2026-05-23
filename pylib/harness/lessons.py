"""lessons — cross-trial per-skill memory ledger.

Each skill has its own append-only JSONL ledger at
``~/skills/<name>/lessons.jsonl``. One JSON object per line. Records
are written by the post-mortem analyst after each trial and read by
both the skill-author (full context) and the mid-corrector (recurring
failure-mode hint).

Record schema (one record per postmortem run for a skill)::

    {
      "trial_id":      "<id>",
      "ts":            "<ISO8601 UTC>",
      "outcome":       "PASS|DEGRADED|FAIL|UNKNOWN",
      "failure_mode":  "<short tag, e.g. 'ik_no_solution'>",
      "summary":       "<2-3 sentences from postmortem summary.md>",
      "proposal_kind": "subtree|skill|none",
      "proposal_name": "<name or null>",
      "score":         0-100 or null,
      "model":         "<model id used>"
    }

Idempotency: an ``append`` for a ``(trial_id, skill_name)`` that
already exists in the ledger is a no-op. Different skills live in
different files so concurrent post-mortems do not contend; the same
skill is sequential by construction (one post-mortem per trial).

This module has no third-party deps — pathlib + json + datetime only.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def _skills_root() -> Path:
    """Resolve the skills root, honoring ``HARNESS_SKILLS_ROOT``.

    Matches the convention used by ``harness.inventory`` and the
    post-mortem agent so the ledger lives next to the skill it
    describes regardless of where the harness is rooted.
    """
    return Path(os.environ.get("HARNESS_SKILLS_ROOT") or (Path.home() / "skills"))


def _ledger_path(skill_name: str) -> Path:
    """Return the canonical ledger path for ``skill_name``.

    The path convention is fixed by spec at
    ``$HARNESS_SKILLS_ROOT/<name>/lessons.jsonl`` (default
    ``~/skills/<name>/lessons.jsonl``).
    """
    return _skills_root() / skill_name / "lessons.jsonl"


def _iter_records(path: Path) -> list[dict]:
    """Load every record from ``path``; tolerate malformed lines."""
    if not path.is_file():
        return []
    out: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            # Skip corrupted line rather than blow up the reader. The
            # writer is append-only one-line-per-record, so a corrupt
            # line implies an external editor or a partial flush.
            continue
    return out


def now_iso() -> str:
    """Return current time as an ISO-8601 UTC string with seconds."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append(skill_name: str, record: dict) -> bool:
    """Append ``record`` to ``skill_name``'s ledger if not already present.

    Idempotency key is the pair ``(trial_id, skill_name)``. If a record
    with the same ``trial_id`` already exists in this skill's ledger
    we return ``False`` without writing. Otherwise we append one JSON
    line and return ``True``.

    Append is done in text mode with ``'a'`` so the kernel guarantees
    each ``write()`` is atomic within the pipe buffer (one line ≤ 4 KB
    on Linux). Same-skill writers are sequential by construction
    (one post-mortem per trial); different skills live in different
    files and so do not contend.
    """
    path = _ledger_path(skill_name)
    trial_id = record.get("trial_id")
    if trial_id is None:
        return False
    # Idempotency check — scan existing records for matching trial_id.
    for existing in _iter_records(path):
        if existing.get("trial_id") == trial_id:
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return True


def recent(skill_name: str, n: int = 20) -> list[dict]:
    """Return up to the last ``n`` records for ``skill_name``, newest first."""
    records = _iter_records(_ledger_path(skill_name))
    if not records:
        return []
    tail = records[-n:] if n > 0 else []
    tail.reverse()
    return tail


def recurring_failure_mode(skill_name: str,
                           window: int = 5) -> Optional[str]:
    """Return the dominant ``failure_mode`` in the last ``window`` records.

    Returns the most common non-empty ``failure_mode`` over the last
    ``window`` records iff it appears in at least 60% of the considered
    records. Returns ``None`` if no clear pattern exists, the window is
    empty, or every record's ``failure_mode`` is missing/empty.

    Records without a ``failure_mode`` field (or with an empty string)
    are still counted in the window's denominator — a recurring failure
    has to dominate the actual recent history, not just the failing
    subset.
    """
    records = _iter_records(_ledger_path(skill_name))
    if not records or window <= 0:
        return None
    window_records = records[-window:]
    modes = [
        str(rec.get("failure_mode") or "").strip()
        for rec in window_records
    ]
    nonempty = [m for m in modes if m]
    if not nonempty:
        return None
    counter = Counter(nonempty)
    top_mode, top_count = counter.most_common(1)[0]
    # Threshold is over the *full* window so a single failure surrounded
    # by passes doesn't count as recurring.
    if (top_count / len(window_records)) >= 0.6:
        return top_mode
    return None


__all__ = ["append", "recent", "recurring_failure_mode", "now_iso"]
