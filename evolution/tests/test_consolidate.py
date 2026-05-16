"""Consolidator: synthetic run_dir + fake Anthropic client writes all 3 artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

import pytest

from harness_evolution import Consolidator


# ---------------------------------------------------------------------------
# Fake Anthropic client + streaming events for the consolidator.
# ---------------------------------------------------------------------------


class _FakeBlock:
    """tool_use content block for write_artifact."""

    def __init__(self, filename: str, content: str) -> None:
        self.type = "tool_use"
        self.name = "write_artifact"
        self.input = {"filename": filename, "content": content}


class _FakeEvent:
    """Stand-in for the SDK's stream event."""

    def __init__(self, block: _FakeBlock) -> None:
        self.type = "content_block_stop"
        self.content_block = block


class _FakeStream:
    """Iterable stream with explicit close()."""

    def __init__(self, events: Iterable[Any]) -> None:
        self._events = list(events)
        self.closed = False

    def __enter__(self) -> "_FakeStream":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.closed = True

    def __iter__(self):
        for ev in self._events:
            if self.closed:
                return
            yield ev

    def close(self) -> None:
        self.closed = True


class _FakeMessages:
    """Stand-in for ``client.messages``."""

    def __init__(self, events: Iterable[Any]) -> None:
        self._events = list(events)
        self.last_kwargs: dict[str, Any] | None = None

    def stream(self, **kwargs: Any) -> _FakeStream:
        self.last_kwargs = kwargs
        return _FakeStream(self._events)


class _FakeClient:
    """Stand-in for anthropic.Anthropic."""

    def __init__(self, events: Iterable[Any]) -> None:
        self.messages = _FakeMessages(events)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_trial(
    trials_dir: Path, trial_id: str, outcome: str, duration_s: float = 12.3
) -> None:
    """Drop a trial.json into trials_dir/<trial_id>/trial.json."""
    d = trials_dir / trial_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "trial.json").write_text(
        json.dumps(
            {
                "trial_id": trial_id,
                "outcome": outcome,
                "duration_s": duration_s,
                "metrics": {},
                "episode_path": f"innate-os/skills/wave/episodes/{trial_id}.h5",
            }
        )
    )


def _build_run_dir(tmp_path: Path, *, n_success: int, n_fail: int) -> Path:
    """Build a run_dir with meta.json + n trial.json files."""
    run_dir = tmp_path / "exp-20260516T201030Z"
    run_dir.mkdir()
    (run_dir / "meta.json").write_text(
        json.dumps(
            {
                "exp_id": run_dir.name,
                "skill": "wave",
                "baseline_skill_version": "abc1234",
                "intent": "warm up",
            }
        )
    )
    trials_dir = run_dir / "trials"
    trials_dir.mkdir()
    i = 0
    for _ in range(n_success):
        i += 1
        _write_trial(trials_dir, f"{run_dir.name}-{i:04d}", "success")
    for _ in range(n_fail):
        i += 1
        _write_trial(trials_dir, f"{run_dir.name}-{i:04d}", "failure_timeout")
    return run_dir


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_consolidate_writes_all_three_artifacts(tmp_path: Path) -> None:
    """Streaming three write_artifact tool_use blocks writes all three files."""
    run_dir = _build_run_dir(tmp_path, n_success=4, n_fail=1)
    events = [
        _FakeEvent(_FakeBlock("summary.md", "# Summary\n12 / 50 = 0.24\n")),
        _FakeEvent(_FakeBlock("proposal.md", "Reduce approach height by 1 cm.\n")),
        _FakeEvent(
            _FakeBlock(
                "proposal.diff",
                "--- a/skills/wave/skill.py\n+++ b/skills/wave/skill.py\n@@ -1 +1 @@\n-old\n+new\n",
            )
        ),
    ]
    consolidator = Consolidator(client=_FakeClient(events))
    result = consolidator.consolidate(run_dir)
    assert set(result.artifacts) == {"summary.md", "proposal.md", "proposal.diff"}
    for name in result.artifacts:
        assert result.artifacts[name].is_file()
        assert result.artifacts[name].read_text()
    # Success rate aggregated correctly: 4 / 5.
    assert result.n_trials == 5
    assert result.n_success == 4
    assert result.success_rate == pytest.approx(0.8)
    # 0.8 >= default threshold 0.6 -> publishable.
    assert result.publishable is True


def test_consolidate_gates_publishable_on_threshold(tmp_path: Path) -> None:
    """Success rate < threshold -> publishable False."""
    run_dir = _build_run_dir(tmp_path, n_success=1, n_fail=9)
    events = [
        _FakeEvent(_FakeBlock("summary.md", "1/10")),
        _FakeEvent(_FakeBlock("proposal.md", "redo")),
        _FakeEvent(_FakeBlock("proposal.diff", "")),
    ]
    result = Consolidator(client=_FakeClient(events)).consolidate(run_dir)
    assert result.success_rate == pytest.approx(0.1)
    assert result.publishable is False


def test_consolidate_handles_empty_trials_dir(tmp_path: Path) -> None:
    """No trial.json files -> n=0, success_rate=0, still writes artifacts."""
    run_dir = tmp_path / "exp-empty"
    run_dir.mkdir()
    (run_dir / "trials").mkdir()
    (run_dir / "meta.json").write_text(
        json.dumps(
            {
                "exp_id": "exp-empty",
                "skill": "wave",
                "baseline_skill_version": "HEAD",
                "intent": "",
            }
        )
    )
    events = [
        _FakeEvent(_FakeBlock("summary.md", "no trials")),
        _FakeEvent(_FakeBlock("proposal.md", "n/a")),
        _FakeEvent(_FakeBlock("proposal.diff", "")),
    ]
    result = Consolidator(client=_FakeClient(events)).consolidate(run_dir)
    assert result.n_trials == 0
    assert result.success_rate == 0.0
    assert result.publishable is False
    assert (result.out_dir / "summary.md").read_text() == "no trials"


def test_consolidate_skips_malformed_trial_json(tmp_path: Path) -> None:
    """A corrupt trial.json is skipped, not fatal."""
    run_dir = _build_run_dir(tmp_path, n_success=2, n_fail=0)
    # Add a broken trial.
    bad = run_dir / "trials" / "broken"
    bad.mkdir()
    (bad / "trial.json").write_text("{not json")
    # Add a trial.json with the wrong outcome enum value (extra-forbid -> drop).
    bogus = run_dir / "trials" / "bogus"
    bogus.mkdir()
    (bogus / "trial.json").write_text(
        json.dumps({"trial_id": "x", "outcome": "spaghetti", "duration_s": 1.0})
    )

    events = [
        _FakeEvent(_FakeBlock("summary.md", "ok")),
        _FakeEvent(_FakeBlock("proposal.md", "ok")),
        _FakeEvent(_FakeBlock("proposal.diff", "")),
    ]
    result = Consolidator(client=_FakeClient(events)).consolidate(run_dir)
    assert result.n_trials == 2  # only the two well-formed successes


def test_consolidate_ignores_unrecognized_artifact_names(tmp_path: Path) -> None:
    """Tool calls with disallowed filenames are dropped on the floor."""
    run_dir = _build_run_dir(tmp_path, n_success=1, n_fail=0)
    events = [
        _FakeEvent(_FakeBlock("summary.md", "ok")),
        _FakeEvent(_FakeBlock("rogue.txt", "should be ignored")),
        _FakeEvent(_FakeBlock("proposal.md", "ok")),
        _FakeEvent(_FakeBlock("proposal.diff", "")),
    ]
    result = Consolidator(client=_FakeClient(events)).consolidate(run_dir)
    assert "rogue.txt" not in result.artifacts
    assert not (result.out_dir / "rogue.txt").exists()
