"""PRAgent: gh-missing fallback and gh-available (mocked) success path."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from harness_evolution.pr_agent import (
    PRAgent,
    build_pr_body,
    build_pr_title,
)


@pytest.fixture
def fixture_dir(tmp_path: Path) -> Path:
    """Create a summary.md + eval.json under tmp; return its dir."""
    eval_payload: dict[str, Any] = {
        "skill": "pick_socks",
        "branch": "skill/pick_socks/exp-20260516T201030Z",
        "exp_id": "exp-20260516T201030Z",
        "n_trials": 20,
        "success_rate": 0.7,
        "ci_95_low": 0.48,
        "ci_95_high": 0.85,
        "per_failure_kind": {"failure_timeout": 6},
    }
    (tmp_path / "eval.json").write_text(json.dumps(eval_payload))
    (tmp_path / "summary.md").write_text("# Summary\nGood gains on sock-pick.\n")
    return tmp_path


def test_build_pr_title_format(fixture_dir: Path) -> None:
    """Title matches `[skill:<name>] <exp_id> +Δpp (n=<eval>)`."""
    title = build_pr_title(
        fixture_dir / "eval.json", baseline_rate=0.5,
    )
    assert title == "[skill:pick_socks] exp-20260516T201030Z +20.0pp (n=20)"


def test_build_pr_title_unknown_baseline(fixture_dir: Path) -> None:
    """Without a baseline rate the delta renders as ?pp."""
    title = build_pr_title(fixture_dir / "eval.json")
    assert "?pp" in title


def test_build_pr_body_includes_summary(fixture_dir: Path) -> None:
    """Body keeps summary verbatim + links eval.json."""
    body = build_pr_body(
        fixture_dir / "summary.md", fixture_dir / "eval.json",
        wandb_url="https://wandb.example/run/1",
        dropped=["traces/3.jsonl: low confidence"],
    )
    assert "# Summary" in body
    assert "eval.json" in body
    assert "wandb.example" in body
    assert "traces/3.jsonl" in body


def test_open_pr_falls_back_when_gh_missing(fixture_dir: Path) -> None:
    """Without gh on PATH we write .pr-pending.md next to eval.json."""
    agent = PRAgent(gh_bin="")  # explicit no-gh
    result = agent.open_pr(
        "skill/pick_socks/exp-X",
        fixture_dir / "summary.md",
        fixture_dir / "eval.json",
        baseline_rate=0.5,
    )
    assert result.opened is False
    assert "not installed" in result.reason
    pending = fixture_dir / ".pr-pending.md"
    assert pending.is_file()
    text = pending.read_text()
    assert "[skill:pick_socks]" in text
    assert "Summary" in text


def test_open_pr_with_mocked_gh_constructs_correct_title(fixture_dir: Path) -> None:
    """Mocked gh runner: capture cmd, return success; PRResult.opened=True."""
    captured: dict[str, Any] = {}

    def fake_runner(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        """Record cmd, pretend gh succeeded with a URL on stdout."""
        captured["cmd"] = cmd
        return SimpleNamespace(
            returncode=0,
            stdout="https://github.com/innate/innate-os/pull/42\n",
            stderr="",
        )

    agent = PRAgent(gh_bin="/usr/local/bin/gh", runner=fake_runner)
    result = agent.open_pr(
        "skill/pick_socks/exp-20260516T201030Z",
        fixture_dir / "summary.md",
        fixture_dir / "eval.json",
        baseline_rate=0.5,
    )
    assert result.opened is True
    assert result.url and result.url.endswith("/pull/42")
    cmd = captured["cmd"]
    assert "--title" in cmd
    title = cmd[cmd.index("--title") + 1]
    assert title.startswith("[skill:pick_socks]")
    assert "+20.0pp" in title
    assert "(n=20)" in title


def test_open_pr_falls_back_when_gh_fails(fixture_dir: Path) -> None:
    """Non-zero gh exit triggers the fallback writer with the stderr reason."""

    def fake_runner(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        """Pretend gh exited 1 with a useful stderr."""
        return SimpleNamespace(returncode=1, stdout="", stderr="no remote configured")

    agent = PRAgent(gh_bin="/usr/local/bin/gh", runner=fake_runner)
    result = agent.open_pr(
        "skill/pick_socks/exp-X",
        fixture_dir / "summary.md",
        fixture_dir / "eval.json",
        baseline_rate=0.5,
    )
    assert result.opened is False
    assert "exited 1" in result.reason
    assert (fixture_dir / ".pr-pending.md").is_file()
