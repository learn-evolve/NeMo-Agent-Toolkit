# doctor_checks — sanity probes invoked by `harness doctor`.
# Each check writes one human-readable line per finding (status + path +
# short snippet) and contributes to a fail count. stdlib + yaml only.
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Iterable

from harness.inventory import (
    AGENTS_ROOT,
    HARNESS_ROOT,
    SKILLS_ROOT,
    build_inventory,
)

_STUB_MARKERS = ("STUB", "TBD", "FIXME")
_TODO_RE = re.compile(r"(?i)\btodo\b")
_CONT_SERVICE_RE = re.compile(r'^\s*"([A-Za-z][A-Za-z0-9_\-]*):')
_README_TABLE_NAME_RE = re.compile(r"`([A-Za-z][A-Za-z0-9_\-]*)`")

# CONTINUOUS_SERVICES entries that are ROS-side launches / bridges shipped as
# ament packages rather than ~/skills/ dirs. The doctor knows about these so it
# doesn't flag them as drift; new entries should be added here only when they
# truly live outside the skills/agents inventory.
_ROS_SIDE_SERVICES = frozenset({
    "maurice_sensors",
    "maurice_bringup",
    "brain_harness_bridge",
})


def _fail(msg: str) -> None:
    sys.stdout.write(f"[FAIL] {msg}\n")


def _warn(msg: str) -> None:
    sys.stdout.write(f"[WARN] {msg}\n")


def _ok(msg: str) -> None:
    sys.stdout.write(f"[ ok ] {msg}\n")


def _section(title: str) -> None:
    sys.stdout.write(f"\n== {title} ==\n")


def _first_offending_line(body: str) -> str:
    for line in body.splitlines():
        if any(m in line for m in _STUB_MARKERS) or _TODO_RE.search(line):
            return line.strip()[:140]
    return ""


def check_success_md_not_stub() -> int:
    _section("SUCCESS.md not STUB")
    fails = 0
    if not SKILLS_ROOT.is_dir():
        _warn(f"skills root missing: {SKILLS_ROOT}")
        return 0
    for d in sorted(SKILLS_ROOT.iterdir()):
        if not d.is_dir():
            continue
        s = d / "SUCCESS.md"
        if not s.is_file():
            continue
        try:
            body = s.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            _fail(f"{s}: read error: {e}")
            fails += 1
            continue
        bad = any(m in body for m in _STUB_MARKERS) or bool(_TODO_RE.search(body))
        if bad:
            snippet = _first_offending_line(body)
            _fail(f"{s} STUB/TODO/TBD/FIXME present: {snippet!r}")
            fails += 1
    if fails == 0:
        _ok("no STUB/TODO/TBD/FIXME markers in any SUCCESS.md")
    return fails


def check_success_md_present() -> int:
    _section("SUCCESS.md present for every skill")
    fails = 0
    if not SKILLS_ROOT.is_dir():
        return 0
    for d in sorted(SKILLS_ROOT.iterdir()):
        if not d.is_dir():
            continue
        if not (d / "SKILL.md").is_file():
            continue
        if not (d / "SUCCESS.md").is_file():
            _fail(f"{d}/SUCCESS.md missing (SKILL.md exists)")
            fails += 1
    if fails == 0:
        _ok("every skill with SKILL.md also has SUCCESS.md")
    return fails


def _parse_continuous_services(up_sh: Path) -> list[str]:
    if not up_sh.is_file():
        return []
    names: list[str] = []
    in_block = False
    for raw in up_sh.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0]  # strip trailing comments
        stripped = line.strip()
        if not in_block:
            if stripped.startswith("CONTINUOUS_SERVICES=("):
                in_block = True
            continue
        if stripped.startswith(")"):
            break
        m = _CONT_SERVICE_RE.match(line)
        if m:
            names.append(m.group(1))
    return names


def _parse_routes_targets(routes_yaml: Path) -> list[str]:
    if not routes_yaml.is_file():
        return []
    try:
        import yaml
        data = yaml.safe_load(routes_yaml.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    targets = data.get("targets") or {}
    if isinstance(targets, dict):
        return sorted(targets.keys())
    return []


def _readme_skill_names(readme: Path) -> set[str]:
    if not readme.is_file():
        return set()
    text = readme.read_text(encoding="utf-8", errors="replace")
    # Only count backtick-quoted names that appear in role tables (skip code
    # blocks and prose mentions of the tools/paths). Cheap heuristic: every
    # backticked identifier in the file. Drift is reported as WARN anyway.
    return set(_README_TABLE_NAME_RE.findall(text))


def check_inventory_drift() -> int:
    _section("inventory drift (CONTINUOUS_SERVICES / routes.yaml / README.md)")
    fails = 0
    inv = build_inventory()
    skill_names = {s["name"] for s in inv["skills"]}
    skill_dirs = {Path(s["path"]).name for s in inv["skills"]}
    agent_names = {a["name"] for a in inv["agents"]}
    agent_dirs = {Path(a["path"]).name for a in inv["agents"]}
    known = skill_names | skill_dirs | agent_names | agent_dirs

    up_sh = HARNESS_ROOT / "cmd" / "stack" / "up.sh"
    cont_services = _parse_continuous_services(up_sh)
    missing_cont = [
        n for n in cont_services if n not in known and n not in _ROS_SIDE_SERVICES
    ]
    for n in missing_cont:
        _fail(f"CONTINUOUS_SERVICES entry has no skill/agent dir: {n} ({up_sh})")
        fails += 1
    if cont_services and not missing_cont:
        _ok(f"{len(cont_services)} CONTINUOUS_SERVICES entries all resolve")

    routes_yaml = HARNESS_ROOT / "contracts" / "routes.yaml"
    targets = _parse_routes_targets(routes_yaml)
    missing_targets = [t for t in targets if t not in known]
    for t in missing_targets:
        _fail(f"routes.yaml target has no skill/agent dir: {t} ({routes_yaml})")
        fails += 1
    if targets and not missing_targets:
        _ok(f"{len(targets)} routes.yaml targets all resolve")

    skills_readme = SKILLS_ROOT / "README.md"
    readme_names = _readme_skill_names(skills_readme)
    skills_not_in_readme = sorted(
        n for n in skill_dirs if n not in readme_names and n not in _readme_skill_names_ignore()
    )
    for n in skills_not_in_readme:
        _warn(f"skill not mentioned in {skills_readme}: {n}")
    if skill_dirs and not skills_not_in_readme:
        _ok(f"all {len(skill_dirs)} skills referenced in {skills_readme}")

    return fails


def _readme_skill_names_ignore() -> set[str]:
    # Names we expect to be absent from the role tables (e.g. ROS-side bridges
    # that ship as packages, not ~/skills/ dirs). Empty for now — left as a
    # narrow allowlist hook so future false positives don't require rewriting
    # the parser.
    return set()


def run() -> int:
    fails = 0
    fails += check_success_md_not_stub()
    fails += check_success_md_present()
    fails += check_inventory_drift()
    sys.stdout.write("\n")
    if fails:
        sys.stdout.write(f"[FAIL] doctor_checks: {fails} failure(s)\n")
    else:
        sys.stdout.write("[ ok ] doctor_checks: all checks pass\n")
    return fails


if __name__ == "__main__":
    sys.exit(0 if run() == 0 else 1)
