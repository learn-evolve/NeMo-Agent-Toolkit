"""Inventory helpers shared by OE wrappers and BT authoring.

The helpers intentionally stay dependency-light and best-effort: they scan the
local skills, agents, innate-os primitives, and a few high-value harness files
to produce compact context files for LLM/OE steps. Failure to read one source
does not make prompt refinement or plan synthesis fail.
"""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any


HARNESS_ROOT = Path(os.environ.get("HARNESS_ROOT", Path.home() / ".learning-harness"))
SKILLS_ROOT = Path(os.environ.get("HARNESS_SKILLS_ROOT", Path.home() / "skills"))
AGENTS_ROOT = Path(os.environ.get("HARNESS_AGENTS_ROOT", Path.home() / "agents"))
INNATE_OS_ROOT = Path(os.environ.get("INNATE_OS_ROOT", Path.home() / "innate-os"))


def _read(path: Path, max_chars: int = 6000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def _first_lines(path: Path, max_lines: int = 24) -> str:
    return "\n".join(_read(path).splitlines()[:max_lines]).strip()


def _module_doc(path: Path, max_lines: int = 12) -> str:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return ""
    doc = ast.get_docstring(tree) or ""
    return "\n".join(doc.splitlines()[:max_lines]).strip()


def _skill_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not SKILLS_ROOT.is_dir():
        return rows
    for item in sorted(SKILLS_ROOT.iterdir()):
        if not item.is_dir():
            continue
        skill_py = item / "skill.py"
        if not skill_py.is_file():
            continue
        rows.append({
            "kind": "skill",
            "name": item.name,
            "path": str(item),
            "summary": _first_lines(item / "SKILL.md", 10) or _module_doc(skill_py, 8),
            "entrypoint": str(skill_py),
        })
    return rows


def _agent_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not AGENTS_ROOT.is_dir():
        return rows
    for item in sorted(AGENTS_ROOT.iterdir()):
        if not item.is_dir():
            continue
        agent_py = item / "agent.py"
        if not agent_py.is_file():
            continue
        rows.append({
            "kind": "agent",
            "name": item.name,
            "path": str(item),
            "summary": _first_lines(item / "AGENT.md", 10) or _module_doc(agent_py, 8),
            "entrypoint": str(agent_py),
        })
    return rows


def _innate_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for base in (INNATE_OS_ROOT / "skills", INNATE_OS_ROOT / "agents"):
        if not base.is_dir():
            continue
        for py in sorted(base.glob("*.py")):
            rows.append({
                "kind": f"innate-{base.name[:-1] if base.name.endswith('s') else base.name}",
                "name": py.stem,
                "path": str(py),
                "summary": _module_doc(py, 8),
                "entrypoint": str(py),
            })
    return rows


def capability_rows() -> list[dict[str, Any]]:
    return _skill_rows() + _agent_rows() + _innate_rows()


def build_capability_inventory() -> str:
    lines = ["# Available capabilities"]
    for row in capability_rows():
        summary = row["summary"] or "(no summary found)"
        lines.append(
            f"\n## {row['kind']}: {row['name']}\n"
            f"- path: `{row['path']}`\n"
            f"- entrypoint: `{row['entrypoint']}`\n\n"
            f"{summary}"
        )
    return "\n".join(lines).strip() + "\n"


def write_inventory_file(path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_capability_inventory(), encoding="utf-8")
    return out


def write_capability_table_json(path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(capability_rows(), indent=2) + "\n", encoding="utf-8")
    return out


def write_capability_table_markdown(path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Capability Table", "", "| kind | name | entrypoint |", "| --- | --- | --- |"]
    for row in capability_rows():
        lines.append(f"| {row['kind']} | `{row['name']}` | `{row['entrypoint']}` |")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def write_room_summary_file(path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    sources = [
        HARNESS_ROOT / "state" / "snapshots",
        HARNESS_ROOT / "state" / "arm_explore",
        INNATE_OS_ROOT / "data" / "robot_info.json",
        INNATE_OS_ROOT / "os_config.yaml",
    ]
    lines = ["# Room / Robot Summary", ""]
    for src in sources:
        if src.exists():
            lines.append(f"- `{src}` exists")
            if src.is_file():
                snippet = _read(src, 1200).strip()
                if snippet:
                    lines.append("")
                    lines.append("```")
                    lines.append(snippet)
                    lines.append("```")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def write_codebase_pointers_file(path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pointers = [
        HARNESS_ROOT / "learning-harness" / "root.json",
        HARNESS_ROOT / "learning-harness" / "subtrees" / "trial-loop.json",
        HARNESS_ROOT / "contracts" / "bt.schema.json",
        HARNESS_ROOT / "contracts" / "routes.yaml",
        HARNESS_ROOT / "cmd" / "stack" / "up.sh",
        SKILLS_ROOT / "bt-runner" / "skill.py",
        AGENTS_ROOT / "high-planner" / "agent.py",
        AGENTS_ROOT / "high-postmortem" / "agent.py",
    ]
    lines = ["# Codebase Pointers", ""]
    for pointer in pointers:
        lines.append(f"- `{pointer}` {'exists' if pointer.exists() else 'missing'}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def write_full_oe_context(directory: str | Path) -> list[Path]:
    out_dir = Path(directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [
        write_inventory_file(out_dir / "available_capabilities.md"),
        write_capability_table_json(out_dir / "capabilities.json"),
        write_capability_table_markdown(out_dir / "capabilities_table.md"),
        write_room_summary_file(out_dir / "room_summary.md"),
        write_codebase_pointers_file(out_dir / "codebase_pointers.md"),
    ]
    return paths
