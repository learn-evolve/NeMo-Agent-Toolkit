from __future__ import annotations

import json

from harness.trial_index import find_indexed_trials, write_index


def test_write_index_summarizes_trial_artifacts_and_markers(tmp_path) -> None:
    trial_dir = tmp_path / "runs" / "exp-1" / "trials" / "trial-1"
    trial_dir.mkdir(parents=True)
    (trial_dir / "trial.json").write_text(
        json.dumps(
            {
                "spec": {"trial_id": "trial-1", "exp_id": "exp-1", "skill": "pick"},
                "result": {"outcome": "failure", "reason": "dropped"},
                "opened_ts": 10.0,
                "closed_ts": 12.3456,
            }
        )
    )
    (trial_dir / "log.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"event": "start"}),
                json.dumps({"event": "attempt.failure", "reason": "miss"}),
                "not-json",
                json.dumps({"event": "ctl.plan.rejected"}),
            ]
        )
        + "\n"
    )
    (trial_dir / "narration.jsonl").write_text("operator said hello")
    (trial_dir / "episode.h5").write_bytes(b"h5")
    (trial_dir / "bag.READY").write_text(
        json.dumps({"bag_size_b": 100, "topic_count": 3, "duration_s": 2})
    )
    (trial_dir / ".hf_pushed").write_text(json.dumps({"commit_url": "https://example"}))
    (trial_dir / ".hf_verified").write_text("{}")

    out = write_index(trial_dir)
    data = json.loads(out.read_text())

    assert data["schema"] == "trial_index/v1"
    assert data["trial_id"] == "trial-1"
    assert data["skill"] == "pick"
    assert data["duration_s"] == 2.346
    assert data["outcome"] == "failure"
    assert data["bag"]["topic_count"] == 3
    assert data["hdf5"]["size_b"] == 2
    assert [event["event"] for event in data["events"]["failures"]] == [
        "attempt.failure",
        "ctl.plan.rejected",
    ]
    assert data["narration_excerpt"] == "operator said hello"
    assert data["hf"]["pushed"] is True
    assert data["hf"]["verified"] is True


def test_find_indexed_trials_returns_trial_directories(tmp_path) -> None:
    first = tmp_path / "exp-a" / "trials" / "trial-a"
    second = tmp_path / "exp-b" / "trials" / "trial-b"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "index.json").write_text("{}")
    (second / "index.json").write_text("{}")

    assert set(find_indexed_trials(tmp_path)) == {first, second}
