"""Minimal BT compiler compatibility layer for behavior-tree-runner."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import py_trees


@dataclass
class TickCtx:
    narration: Any
    redis: Any
    blackboard: dict[str, Any]
    skills_root: Path
    harness_root: Path


def validate_tree(tree: dict[str, Any]) -> str | None:
    if not isinstance(tree, dict):
        return "tree must be an object"
    if "root" not in tree:
        return "tree missing root"
    if not isinstance(tree["root"], dict):
        return "root must be an object"
    return None


def tree_uses_llm(tree: dict[str, Any]) -> bool:
    return "llm" in repr(tree).lower()


def tree_bus_wait_channels(tree: dict[str, Any]) -> set[str]:
    channels: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            channel = node.get("channel")
            if node.get("type") == "bus_wait" and isinstance(channel, str):
                channels.add(channel)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(tree)
    return channels


def load_and_compile(tree_path: Path, ctx: TickCtx) -> tuple[dict[str, Any], py_trees.behaviour.Behaviour]:
    import json

    tree = json.loads(Path(tree_path).read_text(encoding="utf-8"))
    err = validate_tree(tree)
    if err is not None:
        raise ValueError(err)

    class Success(py_trees.behaviour.Behaviour):
        def update(self) -> py_trees.common.Status:
            return py_trees.common.Status.SUCCESS

    return tree, Success(name=str(tree.get("tree_id") or tree_path.stem))
