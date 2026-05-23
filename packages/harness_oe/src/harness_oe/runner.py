"""Local OpenEvolve project runner boundary.

The real OpenEvolve package is optional in this harness workspace. This module
still gives `harness oe run` a concrete, testable behavior: validate the project
layout, run the project's deterministic evaluator against its seed program, and
write a run artifact under `runs/oe/`.
"""

from __future__ import annotations

import importlib.util
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent / "projects"
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RUN_ROOT = REPO_ROOT / "runs" / "oe"


@dataclass(frozen=True)
class OERunResult:
    """Summary of one local OE project run."""

    project: str
    project_dir: Path
    run_dir: Path
    program_path: Path
    config_path: Path
    evaluator_path: Path
    iterations_requested: int
    status: str
    metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "project": self.project,
            "project_dir": str(self.project_dir),
            "run_dir": str(self.run_dir),
            "program_path": str(self.program_path),
            "config_path": str(self.config_path),
            "evaluator_path": str(self.evaluator_path),
            "iterations_requested": self.iterations_requested,
            "status": self.status,
            "metrics": self.metrics,
        }


def list_projects(project_root: Path = PROJECT_ROOT) -> list[str]:
    """Return project names that contain the required OE seed files."""

    if not project_root.exists():
        return []
    projects: list[str] = []
    for path in sorted(project_root.iterdir()):
        if not path.is_dir():
            continue
        if (path / "config.yaml").exists() and (path / "initial_program.md").exists():
            projects.append(path.name)
    return projects


def _project_dir(project: str) -> Path:
    harness_root = Path(os.environ.get("HARNESS_ROOT", REPO_ROOT))
    local = harness_root / "oe" / project
    if (local / "config.yaml").exists() or (local / "initial_program.md").exists():
        return local
    return PROJECT_ROOT / project


def run_project(
    project: str,
    *,
    iterations: int = 5,
    run_root: Path = DEFAULT_RUN_ROOT,
) -> OERunResult:
    """Validate and score one OE project seed.

    This is intentionally deterministic. It preserves the OE project layout and
    evaluator contract while avoiding a hard dependency on an OpenEvolve runtime
    that is not installed in the workspace today.
    """

    if not project or "/" in project or project.startswith("."):
        raise ValueError(f"Invalid OE project name: {project!r}")
    if iterations < 0:
        raise ValueError("iterations must be >= 0")

    project_dir = _project_dir(project)
    config_path = project_dir / "config.yaml"
    program_path = project_dir / "initial_program.md"
    evaluator_path = project_dir / "evaluator.py"

    missing = [p.name for p in (config_path, program_path, evaluator_path) if not p.exists()]
    if missing:
        available = ", ".join(list_projects()) or "(none)"
        raise FileNotFoundError(
            f"OE project {project!r} is missing {', '.join(missing)}. Available projects: {available}"
        )

    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(config, dict):
        raise ValueError(f"{config_path} must contain a YAML mapping")

    metrics = _evaluate(evaluator_path, program_path)
    run_dir = run_root / project / time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    run_dir.mkdir(parents=True, exist_ok=True)

    result = OERunResult(
        project=project,
        project_dir=project_dir,
        run_dir=run_dir,
        program_path=program_path,
        config_path=config_path,
        evaluator_path=evaluator_path,
        iterations_requested=iterations,
        status="seed_evaluated",
        metrics=metrics,
    )
    (run_dir / "result.json").write_text(json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    best_dir = run_dir / "best"
    best_dir.mkdir(exist_ok=True)
    (best_dir / "best_program.md").write_text(program_path.read_text(encoding="utf-8"), encoding="utf-8")
    (best_dir / "best_program_info.json").write_text(
        json.dumps({"metrics": metrics, "status": result.status}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return result


def _evaluate(evaluator_path: Path, program_path: Path) -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location(f"harness_oe_project_{evaluator_path.parent.name}_evaluator", evaluator_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load evaluator at {evaluator_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    evaluate = getattr(module, "evaluate", None)
    if not callable(evaluate):
        raise AttributeError(f"{evaluator_path} must define callable evaluate(program_path)")
    metrics = evaluate(str(program_path))
    if not isinstance(metrics, dict):
        raise TypeError(f"{evaluator_path}.evaluate() must return a dict")
    return metrics
