"""
evaluator.py — rubric scorer for the BT-orchestration plan-evolution project.

Returns a dict[str, float] with the metrics openevolve maximizes. The
combined_score is the simple mean of the rubric dimensions, so individual
metrics also stay informative for the database/visualizer.

The scoring is deterministic and dependency-free; openevolve calls this
inside a fresh process per candidate program.
"""
from __future__ import annotations

import re
from pathlib import Path


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


REQUIRED_SECTIONS = (
    "Goal",
    "Existing pieces",
    "Architecture",
    "taxonomy",
    "Evolution loop",
    "Voice",
    "Milestones",
    "Failure modes",
)

KEY_FILES = (
    "behavior-tree-runner",
    "bt.schema.json",
    "high-planner",
    "high-postmortem",
    "evt.log",
    "swarm.narration",
    "innate-os",
    "~/skills",
    "~/agents",
)

KEY_CONCEPTS = (
    "orchestrator",
    "sub-skill",
    "retry",
    "fallback",
    "voice",
    "data collection",
    "online",
    "BehaviorTree.CPP",
    "JSON Patch",
    "tick",
)

# The new ROS BT package MUST NOT be called *bt_provisioner* — that name
# already exists in innate-os and refers to the BLE Bluetooth provisioner.
FORBIDDEN_NAMES = ("maurice_bt_provisioner",)


def _section_score(text: str) -> float:
    lowered = text.lower()
    hit = sum(1 for s in REQUIRED_SECTIONS if s.lower() in lowered)
    return hit / len(REQUIRED_SECTIONS)


def _files_score(text: str) -> float:
    hit = sum(1 for f in KEY_FILES if f in text)
    return hit / len(KEY_FILES)


def _concepts_score(text: str) -> float:
    lowered = text.lower()
    hit = sum(1 for c in KEY_CONCEPTS if c.lower() in lowered)
    return hit / len(KEY_CONCEPTS)


def _length_score(text: str) -> float:
    # Target window: 1500..5000 words. Triangular score peaking at the midpoint.
    words = len(text.split())
    lo, hi = 1500, 5000
    if words < lo:
        return max(0.0, words / lo)
    if words > hi:
        return max(0.0, 1.0 - (words - hi) / hi)
    mid = (lo + hi) / 2
    return 1.0 - abs(words - mid) / (hi - lo) * 2 * 0.5


def _milestones_score(text: str) -> float:
    # Count enumerated milestones under any "Milestones" heading.
    lines = text.splitlines()
    in_block = False
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped.lower().startswith(("## ", "# ", "### ")) and "milestone" in stripped.lower():
            in_block = True
            continue
        if in_block and stripped.startswith(("# ", "## ", "### ")):
            break
        if in_block and re.match(r"^\s*(\d+\.|-)\s+\S", line):
            count += 1
    if count == 0:
        return 0.0
    return min(1.0, count / 5.0)


def _no_forbidden_score(text: str) -> float:
    return 0.0 if any(name in text for name in FORBIDDEN_NAMES) else 1.0


def _code_block_score(text: str) -> float:
    # Reward at least one fenced code block (BT JSON snippet, diagram, etc.).
    fences = text.count("```")
    return 1.0 if fences >= 2 else (0.5 if fences == 1 else 0.0)


def evaluate(program_path: str) -> dict:
    text = _read(program_path)

    metrics = {
        "sections": _section_score(text),
        "files":    _files_score(text),
        "concepts": _concepts_score(text),
        "length":   _length_score(text),
        "milestones": _milestones_score(text),
        "code_blocks": _code_block_score(text),
        "no_forbidden_names": _no_forbidden_score(text),
    }
    # Hard penalty if the BLE provisioner name is reused as a BT package.
    if metrics["no_forbidden_names"] == 0.0:
        metrics["combined_score"] = 0.0
    else:
        vals = [v for k, v in metrics.items() if k != "no_forbidden_names"]
        metrics["combined_score"] = sum(vals) / len(vals)
    return metrics


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
