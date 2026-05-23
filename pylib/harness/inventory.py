"""Inventory helpers shared by OE wrappers and BT authoring.

The helpers intentionally stay dependency-light and best-effort: they scan the
local skills, agents, innate-os primitives, and a few high-value harness files
to produce compact context files for LLM/OE steps. Failure to read one source
does not make prompt refinement or plan synthesis fail.

This module also exposes `build_inventory()` and a `python -m harness.inventory`
entrypoint that backs `harness inventory` (canonical skill/agent table parsed
from SKILL.md / AGENT.md YAML frontmatter).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover — yaml is in the venv + system site
    yaml = None  # type: ignore[assignment]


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
        SKILLS_ROOT / "behavior-tree-runner" / "skill.py",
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


# ---- canonical inventory (used by `harness inventory` and `harness doctor`) ---

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_STUB_MARKERS = ("STUB", "TBD", "FIXME")
_TODO_RE = re.compile(r"(?i)\btodo\b")


def _parse_frontmatter_loose(block: str) -> dict[str, Any]:
    # Fallback parser for frontmatter where unquoted descriptions contain colons
    # (which strict YAML rejects as ambiguous mappings). Top-level keys are at
    # column 0 (`name:`, `description:`, `metadata:`); nested keys live under
    # an indented `metadata:` block.
    out: dict[str, Any] = {}
    meta: dict[str, Any] = {}
    in_meta = False
    current_key: str | None = None
    for line in block.splitlines():
        stripped = line.rstrip()
        if not stripped:
            continue
        if line.startswith(" ") or line.startswith("\t"):
            if in_meta:
                sub = stripped.strip()
                if ":" in sub:
                    k, _, v = sub.partition(":")
                    meta[k.strip()] = v.strip()
            elif current_key:
                # continuation of previous top-level value
                out[current_key] = (out.get(current_key, "") + " " + stripped.strip()).strip()
            continue
        in_meta = False
        if ":" not in stripped:
            current_key = None
            continue
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "metadata":
            in_meta = True
            current_key = None
            continue
        out[key] = value
        current_key = key
    if meta:
        out["metadata"] = meta
    return out


def _parse_frontmatter(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    block = m.group(1)
    if yaml is not None:
        try:
            data = yaml.safe_load(block) or {}
            if isinstance(data, dict):
                return data
        except yaml.YAMLError:
            pass
    return _parse_frontmatter_loose(block)


def _success_is_stub(success_md: Path) -> bool:
    if not success_md.is_file():
        return False
    try:
        body = success_md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if any(marker in body for marker in _STUB_MARKERS):
        return True
    return bool(_TODO_RE.search(body))


def _skill_inventory_row(skill_dir: Path) -> dict[str, Any]:
    skill_md = skill_dir / "SKILL.md"
    success_md = skill_dir / "SUCCESS.md"
    fm = _parse_frontmatter(skill_md)
    metadata = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    return {
        "name": fm.get("name") or skill_dir.name,
        "description": (fm.get("description") or "").strip(),
        "type": metadata.get("type") or "",
        "path": str(skill_dir),
        "has_success_md": success_md.is_file(),
        "success_is_stub": _success_is_stub(success_md),
    }


def _agent_inventory_row(agent_dir: Path) -> dict[str, Any]:
    agent_md = agent_dir / "AGENT.md"
    fm = _parse_frontmatter(agent_md)
    metadata = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    return {
        "name": fm.get("name") or agent_dir.name,
        "description": (fm.get("description") or "").strip(),
        "tier": metadata.get("tier") or "",
        "path": str(agent_dir),
    }


def build_inventory() -> dict[str, list[dict[str, Any]]]:
    skills: list[dict[str, Any]] = []
    if SKILLS_ROOT.is_dir():
        for item in sorted(SKILLS_ROOT.iterdir()):
            if not item.is_dir():
                continue
            if not (item / "SKILL.md").is_file():
                continue
            skills.append(_skill_inventory_row(item))
    agents: list[dict[str, Any]] = []
    if AGENTS_ROOT.is_dir():
        for item in sorted(AGENTS_ROOT.iterdir()):
            if not item.is_dir():
                continue
            if not (item / "AGENT.md").is_file():
                continue
            agents.append(_agent_inventory_row(item))
    return {"skills": skills, "agents": agents}


def _truncate(s: str, n: int) -> str:
    s = s.replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _print_table(inv: dict[str, list[dict[str, Any]]]) -> None:
    skills = inv["skills"]
    agents = inv["agents"]
    print(f"skills ({len(skills)}):")
    print(f"  {'name':<26} {'type':<20} {'success':<10} description")
    print(f"  {'-'*26} {'-'*20} {'-'*10} {'-'*40}")
    for row in skills:
        if not row["has_success_md"]:
            success = "MISSING"
        elif row["success_is_stub"]:
            success = "STUB"
        else:
            success = "ok"
        print(
            f"  {row['name']:<26} "
            f"{_truncate(row['type'], 20):<20} "
            f"{success:<10} "
            f"{_truncate(row['description'], 60)}"
        )
    print()
    print(f"agents ({len(agents)}):")
    print(f"  {'name':<26} {'tier':<10} description")
    print(f"  {'-'*26} {'-'*10} {'-'*60}")
    for row in agents:
        print(
            f"  {row['name']:<26} "
            f"{_truncate(row['tier'], 10):<10} "
            f"{_truncate(row['description'], 70)}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harness inventory",
        description="Canonical inventory of ~/skills/* and ~/agents/*",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    args = parser.parse_args(argv)
    inv = build_inventory()
    if args.json:
        json.dump(inv, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        _print_table(inv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
