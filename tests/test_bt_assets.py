from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from harness.bt_compile import TickCtx, load_and_compile


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/bt.schema.json").read_text())
TREE_DIRS = (
    ROOT / "learning-harness",
    ROOT / "learning-harness/subtrees",
    ROOT / "learning-harness/proposed",
)


def _tree_files() -> list[Path]:
    files: list[Path] = []
    for tree_dir in TREE_DIRS:
        files.extend(
            path
            for path in tree_dir.glob("*.json")
            if path.name not in {"root.json", "smoke-root.json"} or path.parent == ROOT / "learning-harness"
        )
    return sorted(files)


def _walk_nodes(node: dict):
    yield node
    for child in node.get("children", []):
        yield from _walk_nodes(child)
    if "child" in node:
        yield from _walk_nodes(node["child"])


def test_behavior_tree_json_assets_validate() -> None:
    assert _tree_files()
    for path in _tree_files():
        data = json.loads(path.read_text())
        jsonschema.validate(data, SCHEMA)


def test_root_tree_loads_and_expands_subtrees() -> None:
    tree, root = load_and_compile(
        ROOT / "learning-harness/root.json",
        TickCtx(harness_root=ROOT),
    )

    assert root.name == "root"
    assert tree["root"]["type"] == "sequence"
    assert all(node["type"] != "subtree" for node in _walk_nodes(tree["root"]))
