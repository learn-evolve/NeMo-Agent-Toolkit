"""evaluator.py — rubric scorer for OE seed-2 (task_plan_synth).

Maximizes `combined_score` (mean of the rubric dims). The plan document is
short by design: this is a per-attempt artifact, not a long-form spec.
"""
from __future__ import annotations

import re
from pathlib import Path


REQUIRED_SECTIONS = (
    "Resolved prompt",
    "Why this plan",
    "Step list",
    "Failure modes",
    "Hints for the continuous planner",
)

KEY_TOKENS = (
    "ctl.task.set",
    "ctl.goal.override",
    "ctl.voice.feedback",
    "inspect_scene",
    "base_explore",
)


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _section_score(text: str) -> float:
    lowered = text.lower()
    hit = sum(1 for s in REQUIRED_SECTIONS if s.lower() in lowered)
    return hit / len(REQUIRED_SECTIONS)


def _tokens_score(text: str) -> float:
    hit = sum(1 for t in KEY_TOKENS if t in text)
    return hit / len(KEY_TOKENS)


def _length_score(text: str) -> float:
    # Per-attempt artifact: 150..900 words. Triangular score.
    words = len(text.split())
    lo, hi = 150, 900
    if words < lo:
        return max(0.0, words / lo)
    if words > hi:
        return max(0.0, 1.0 - (words - hi) / hi)
    mid = (lo + hi) / 2
    return 1.0 - abs(words - mid) / (hi - lo) * 2 * 0.5


def _resolved_prompt_score(text: str) -> float:
    """Reward a non-empty Resolved prompt line that isn't the placeholder."""
    m = re.search(r"^##\s*Resolved prompt\s*\n+([^\n]+)", text, re.MULTILINE)
    if not m:
        return 0.0
    line = m.group(1).strip().strip("`").strip()
    if not line or "one-line" in line.lower() or line.startswith("<"):
        return 0.0
    # Slight bonus for imperative-style verb at the start.
    if re.match(r"^(find|pick|place|grasp|move|approach|inspect|scan|orient|drive)",
                line, re.IGNORECASE):
        return 1.0
    return 0.5


def _step_list_score(text: str) -> float:
    """Reward 1..6 enumerated steps under '## Step list'."""
    lines = text.splitlines()
    in_block = False
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("##", "#")) and "step list" in stripped.lower():
            in_block = True
            continue
        if in_block and stripped.startswith(("##", "#")):
            break
        if in_block and re.match(r"^\s*(\d+\.|-)\s+\S", line):
            count += 1
    if count == 0:
        return 0.0
    if count > 6:
        return 0.5
    return min(1.0, count / 3.0)


def _code_block_score(text: str) -> float:
    return 1.0 if text.count("```") >= 2 else (0.5 if text.count("```") == 1 else 0.0)


def evaluate(program_path: str) -> dict:
    text = _read(program_path)
    metrics = {
        "sections":         _section_score(text),
        "tokens":           _tokens_score(text),
        "length":           _length_score(text),
        "resolved_prompt":  _resolved_prompt_score(text),
        "step_list":        _step_list_score(text),
        "code_blocks":      _code_block_score(text),
    }
    metrics["combined_score"] = sum(metrics.values()) / len(metrics)
    return metrics


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
