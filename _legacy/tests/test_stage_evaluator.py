from __future__ import annotations

import json

from harness.stage_evaluator import build_final_manifest, build_vlm_request, capture_stage


def test_capture_stage_writes_offline_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_REDIS_URL", "redis://127.0.0.1:1/0")

    row = capture_stage(
        trial_id="trial-1",
        exp_id="exp-1",
        stage="pre_task",
        step="before_execute",
        task="move red block",
        runs_root=tmp_path,
    )

    assert row.path.is_file()
    data = json.loads(row.path.read_text())
    assert data["schema"] == "stage_capture/v1"
    assert data["trial_id"] == "trial-1"
    assert data["stage"] == "pre_task"
    assert "image_refs" in data
    assert "detections" in data


def test_final_manifest_and_vlm_request_include_before_after(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_REDIS_URL", "redis://127.0.0.1:1/0")
    capture_stage(
        trial_id="trial-2",
        exp_id="exp-2",
        stage="planning",
        step="start",
        runs_root=tmp_path,
    )
    capture_stage(
        trial_id="trial-2",
        exp_id="exp-2",
        stage="post_task",
        step="done",
        outcome_hint="success",
        runs_root=tmp_path,
    )

    manifest_path = build_final_manifest(
        trial_id="trial-2",
        exp_id="exp-2",
        task="pick yellow block",
        runs_root=tmp_path,
    )
    manifest = json.loads(manifest_path.read_text())
    assert manifest["schema"] == "task_evaluation_manifest/v1"
    assert manifest["stage_count"] == 2
    assert manifest["before"]["stage"] == "planning"
    assert manifest["after"]["stage"] == "post_task"

    req_path = build_vlm_request(manifest_path)
    req = json.loads(req_path.read_text())
    assert req["messages"][0]["role"] == "system"
    assert "MANIFEST" in req["messages"][1]["content"]
