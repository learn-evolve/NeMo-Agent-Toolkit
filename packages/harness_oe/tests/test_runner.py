from __future__ import annotations

import json

import pytest

from harness_oe import list_projects, run_project


def test_list_projects_finds_seed_projects() -> None:
    projects = list_projects()

    assert "plan" in projects
    assert "task_prompt_refine" in projects
    assert "task_plan_synth" in projects


def test_run_project_scores_seed_and_writes_artifact(tmp_path) -> None:
    result = run_project("task_prompt_refine", iterations=0, run_root=tmp_path)

    assert result.status == "seed_evaluated"
    assert result.metrics["combined_score"] >= 0
    artifact = result.run_dir / "result.json"
    assert artifact.exists()
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert payload["project"] == "task_prompt_refine"
    assert payload["metrics"] == result.metrics


def test_run_project_rejects_unknown_project(tmp_path) -> None:
    with pytest.raises(FileNotFoundError, match="Available projects"):
        run_project("missing", run_root=tmp_path)
