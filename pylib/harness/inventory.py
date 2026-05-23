"""Lightweight inventory writers used by OE skills."""

from __future__ import annotations

import json
from pathlib import Path


ROOTS = (Path.home() / "skills", Path.home() / "agents")


def _names(root: Path) -> list[str]:
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def capability_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for root in ROOTS:
        kind = root.name[:-1] if root.name.endswith("s") else root.name
        for name in _names(root):
            rows.append({"kind": kind, "name": name, "path": str(root / name)})
    return rows


def write_inventory_file(path: Path) -> None:
    rows = capability_rows()
    lines = ["# Available Capabilities", ""]
    lines.extend(f"- {row['kind']}: {row['name']} ({row['path']})" for row in rows)
    _write(path, "\n".join(lines) + "\n")


def write_capability_table_json(path: Path) -> None:
    _write(path, json.dumps(capability_rows(), indent=2) + "\n")


def write_capability_table_markdown(path: Path) -> None:
    lines = ["| kind | name | path |", "|---|---|---|"]
    lines.extend(f"| {row['kind']} | {row['name']} | `{row['path']}` |" for row in capability_rows())
    _write(path, "\n".join(lines) + "\n")


def write_room_summary_file(path: Path) -> None:
    _write(path, "Robot workspace live summary is supplied by perception and obs_bridge during the trial.\n")


def write_codebase_pointers_file(path: Path) -> None:
    lines = [
        "# Codebase Pointers",
        "",
        "- /home/jetson1/innate-os",
        "- /home/jetson1/skills",
        "- /home/jetson1/agents",
        "- /home/jetson1/.learning-harness",
    ]
    _write(path, "\n".join(lines) + "\n")


def write_full_oe_context(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    write_inventory_file(path / "available_capabilities.md")
    write_room_summary_file(path / "room_summary.md")
    write_codebase_pointers_file(path / "codebase_pointers.md")
    write_capability_table_json(path / "capabilities.json")
    write_capability_table_markdown(path / "capabilities_table.md")
