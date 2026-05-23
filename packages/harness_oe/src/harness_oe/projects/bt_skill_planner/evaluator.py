"""Rubric for modular BT and reusable-skill planning."""

from __future__ import annotations

import json
import re
from pathlib import Path


REQUIRED_SECTIONS = (
    "Goal",
    "Existing Context",
    "Modularity Rules",
    "Perception Pipeline",
    "Behavior Tree",
    "Optional Small Skill Specs",
    "Eval Plan",
    "Failure Modes",
)

EXISTING_REFERENCES = (
    "/home/jetson1/skills",
    "/home/jetson1/agents",
    "/home/jetson1/innate-os",
    "launch_arm_stack",
    "observe",
    "pick-all-blocks",
    "inspect_scene",
    "_skill_eval",
)

PERCEPTION_TOKENS = (
    "image",
    "segment",
    "mask",
    "depth",
    "3D",
    "grasp",
    "verify",
)

MODULARITY_TOKENS = (
    "small reusable",
    "existing skills",
    "separate",
    "contract",
    "behavior tree",
)


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _hit_score(text: str, tokens: tuple[str, ...], *, lower: bool = False) -> float:
    haystack = text.lower() if lower else text
    return sum(1 for token in tokens if (token.lower() if lower else token) in haystack) / len(tokens)


def _section_score(text: str) -> float:
    return _hit_score(text, REQUIRED_SECTIONS, lower=True)


def _bt_json_score(text: str) -> float:
    blocks = re.findall(r"```json\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    for block in blocks:
        try:
            obj = json.loads(block)
        except json.JSONDecodeError:
            continue
        root = obj.get("root") if isinstance(obj, dict) else None
        if isinstance(root, dict) and isinstance(root.get("children"), list):
            return min(1.0, len(root["children"]) / 4.0)
    return 0.0


def _small_skill_score(text: str) -> float:
    specs = re.findall(r"^- `[^`]+`:", text, flags=re.MULTILINE)
    if not specs:
        return 0.0
    if len(specs) > 6:
        return 0.6
    return min(1.0, len(specs) / 3.0)


def _length_score(text: str) -> float:
    words = len(text.split())
    lo, hi = 350, 1800
    if words < lo:
        return words / lo
    if words > hi:
        return max(0.0, 1.0 - (words - hi) / hi)
    return 1.0


def evaluate(program_path: str) -> dict:
    text = _read(program_path)
    metrics = {
        "sections": _section_score(text),
        "existing_references": _hit_score(text, EXISTING_REFERENCES),
        "perception_pipeline": _hit_score(text, PERCEPTION_TOKENS, lower=True),
        "modularity": _hit_score(text, MODULARITY_TOKENS, lower=True),
        "bt_json": _bt_json_score(text),
        "small_skill_specs": _small_skill_score(text),
        "length": _length_score(text),
    }
    metrics["combined_score"] = sum(metrics.values()) / len(metrics)
    return metrics


if __name__ == "__main__":
    import sys

    print(json.dumps(evaluate(sys.argv[1]), indent=2))
