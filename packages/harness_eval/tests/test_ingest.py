from __future__ import annotations

import json

import pytest

from harness_eval import ingest_trial_dir


def test_ingest_trial_dir_writes_atif_trajectory(tmp_path) -> None:
    trial_dir = tmp_path / "exp-a" / "trial-001"
    trial_dir.mkdir(parents=True)
    (trial_dir / "episode.h5").write_bytes(b"")
    (trial_dir / "evt.jsonl").write_text(
        json.dumps(
            {
                "ts": 1.25,
                "tier": "low",
                "agent": "log-stream",
                "event": "ctl.trial.start",
                "trial_id": "trial-001",
                "exp_id": "exp-a",
                "trace_id": None,
                "data": {"ok": True},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (trial_dir / "frames").mkdir()
    (trial_dir / "frames" / "left.png").write_bytes(b"png")

    result = ingest_trial_dir(trial_dir)

    assert result.trial_id == "trial-001"
    assert result.exp_id == "exp-a"
    assert result.h5_present is True
    assert result.frame_count == 1
    assert result.bus_msg_count == 1
    payload = json.loads(result.output_path.read_text(encoding="utf-8"))
    assert payload["schema_version"].startswith("ATIF-v1.")
    assert payload["trajectory_id"] == "trial-001"
    assert payload["agent"]["name"] == "learning-harness"
    assert payload["steps"][0]["message"] == "ctl.trial.start"
    assert payload["final_metrics"]["total_steps"] == 1


def test_ingest_trial_dir_requires_jsonl_sidecars(tmp_path) -> None:
    trial_dir = tmp_path / "trial-empty"
    trial_dir.mkdir()

    with pytest.raises(FileNotFoundError, match="no JSONL sidecars"):
        ingest_trial_dir(trial_dir)
