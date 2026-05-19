"""harness.verify — single-call helper to verify a skill's claimed outcome
against the independent scene critic (`inspect_scene`).

This implements the convention documented in
`.learning-harness/docs/CONVENTIONS.md` under
"Failure checks via `inspect_scene`": every skill that thinks it succeeded
or failed should ask `inspect_scene` to verify against the actual
scene/task before exiting.

## Usage

```python
from harness.verify import verify_outcome

verdict = verify_outcome("operator present in frame", "arrived")
if not verdict["verified"]:
    log.warn("self_report_overridden", reason=verdict.get("reason"))
    return 4  # downgrade to failure
```

## Returns

A dict with at minimum:

- `verified` (bool): True iff `inspect_scene` returned status == "success".
- `reason`  (str)  : "matches_claim" / "inspector_failure" /
                      "inspector_uncertain" / "inspector_unreachable" /
                      "inspector_timeout" / "inspector_unparseable".
- `status`  (str | None): the raw inspect_scene status when available
                           ("success" / "uncertain" / "failure").
- `score`   (float | None): inspect_scene's numeric score.
- `recommendation` (str | None): inspect_scene's suggested next action.

The helper is best-effort: if `inspect_scene` itself is broken (missing,
times out, exits nonzero with no JSON, etc.) we return
`{"verified": False, "reason": "inspector_unreachable"}` rather than
raising. The expectation is that the caller treats verification failures
as a downgrade to FAILURE — but the skill still exits cleanly.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.bus_log import get_logger

log = get_logger("verify")

_DEFAULT_INSPECT = Path(os.environ.get(
    "INSPECT_SCENE_SKILL",
    os.path.expanduser("~/skills/inspect_scene/skill.py"),
))


def _parse_inspect_stdout(stdout: str) -> dict[str, Any] | None:
    """inspect_scene prints a single indented JSON object to stdout.
    Tolerate trailing garbage / leading log noise by hunting for the
    outermost {...} braces."""
    if not stdout:
        return None
    text = stdout.strip()
    if not text:
        return None
    try:
        out = json.loads(text)
        return out if isinstance(out, dict) else None
    except json.JSONDecodeError:
        pass
    # Fallback: locate the outermost JSON object.
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        out = json.loads(text[start:end + 1])
        return out if isinstance(out, dict) else None
    except json.JSONDecodeError:
        return None


def verify_outcome(
    task: str,
    claimed_outcome: str,
    mode: str = "verify",
    timeout_s: float = 8.0,
) -> dict[str, Any]:
    """Ask `inspect_scene` whether the claimed outcome holds in the current
    scene.

    Parameters
    ----------
    task: short natural-language description of the task the skill was
        trying to accomplish (e.g. "operator present in frame",
        "pick up yellow block").
    claimed_outcome: short string describing what the skill thinks
        happened (e.g. "arrived", "picked", "lost_operator"). Echoed back
        in the returned dict so downstream callers can correlate.
    mode: forwarded to `inspect_scene --mode`. inspect_scene only knows
        `scene` / `pickup` / `track`; anything else (including the
        documented sentinel `"verify"`) maps to `scene` since this helper
        is the generic verification path.
    timeout_s: subprocess wall-clock cap. Default 8s — inspect_scene's
        internal brain timeout is 20s but the VLM is optional, and we
        prefer to fail fast and let the caller decide whether to retry.

    Returns
    -------
    A dict with `verified`, `reason`, plus passthrough fields from
    inspect_scene (`status`, `score`, `recommendation`). Never raises.
    """
    skill_path = _DEFAULT_INSPECT
    if not skill_path.is_file():
        log.warn("inspect_scene_missing", path=str(skill_path),
                 claimed_outcome=claimed_outcome)
        return {"verified": False, "reason": "inspector_unreachable",
                "status": None, "score": None, "recommendation": None,
                "claimed_outcome": claimed_outcome}

    inspect_mode = mode if mode in {"scene", "pickup", "track"} else "scene"
    cmd = [
        sys.executable, str(skill_path),
        "--task", str(task),
        "--mode", inspect_mode,
        # Keep verification snappy: skip the cloud VLM call by default so
        # we don't block exit on brain latency. Callers that want the
        # full VLM judgement can subprocess inspect_scene directly.
        "--no-vlm",
        # Short internal timeouts so subprocess overhead stays bounded.
        "--timeout", "0.4",
        "--arm-timeout", "0.6",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max(2.0, float(timeout_s)),
            check=False,
        )
    except subprocess.TimeoutExpired:
        log.warn("inspector_timeout", task=task,
                 claimed_outcome=claimed_outcome, timeout_s=timeout_s)
        return {"verified": False, "reason": "inspector_timeout",
                "status": None, "score": None, "recommendation": None,
                "claimed_outcome": claimed_outcome}
    except Exception as exc:
        log.warn("inspector_unreachable", task=task,
                 claimed_outcome=claimed_outcome, error=str(exc))
        return {"verified": False, "reason": "inspector_unreachable",
                "status": None, "score": None, "recommendation": None,
                "claimed_outcome": claimed_outcome}

    verdict = _parse_inspect_stdout(proc.stdout)
    if verdict is None:
        log.warn("inspector_unparseable", task=task,
                 claimed_outcome=claimed_outcome,
                 rc=proc.returncode,
                 stderr=(proc.stderr or "")[:200])
        return {"verified": False, "reason": "inspector_unparseable",
                "status": None, "score": None, "recommendation": None,
                "claimed_outcome": claimed_outcome}

    status = verdict.get("status")
    score = verdict.get("score")
    rec = verdict.get("recommendation")
    verified = status == "success"
    if verified:
        reason = "matches_claim"
    elif status == "failure":
        reason = "inspector_failure"
    elif status == "uncertain":
        reason = "inspector_uncertain"
    else:
        reason = "inspector_unparseable"
    log.info("verify_outcome", task=task, claimed_outcome=claimed_outcome,
             verified=verified, status=status, score=score, reason=reason)
    return {
        "verified": verified,
        "reason": reason,
        "status": status,
        "score": score,
        "recommendation": rec,
        "claimed_outcome": claimed_outcome,
    }
