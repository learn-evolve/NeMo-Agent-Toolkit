from __future__ import annotations

import json
import subprocess
import sys

import pytest

from harness import verify


def test_parse_inspect_stdout_accepts_clean_and_noisy_json() -> None:
    assert verify._parse_inspect_stdout('{"status":"success"}') == {"status": "success"}
    assert verify._parse_inspect_stdout('log\n{"status":"failure"}\ntrailing') == {
        "status": "failure"
    }
    assert verify._parse_inspect_stdout("") is None
    assert verify._parse_inspect_stdout("not json") is None
    assert verify._parse_inspect_stdout("[1, 2]") is None


def test_verify_outcome_returns_unreachable_when_inspector_missing(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(verify, "_DEFAULT_INSPECT", tmp_path / "missing.py")

    result = verify.verify_outcome("task", "claimed")

    assert result["verified"] is False
    assert result["reason"] == "inspector_unreachable"
    assert result["claimed_outcome"] == "claimed"


@pytest.mark.parametrize(
    ("status", "reason", "verified"),
    [
        ("success", "matches_claim", True),
        ("failure", "inspector_failure", False),
        ("uncertain", "inspector_uncertain", False),
        ("weird", "inspector_unparseable", False),
    ],
)
def test_verify_outcome_maps_inspector_status(monkeypatch, tmp_path, status, reason, verified) -> None:
    inspector = tmp_path / "inspect.py"
    inspector.write_text("print('placeholder')\n")
    monkeypatch.setattr(verify, "_DEFAULT_INSPECT", inspector)

    completed = subprocess.CompletedProcess(
        args=[sys.executable, str(inspector)],
        returncode=0,
        stdout=json.dumps({"status": status, "score": 0.75, "recommendation": "next"}),
        stderr="",
    )
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: completed)

    result = verify.verify_outcome("task", "claimed", mode="verify")

    assert result["verified"] is verified
    assert result["reason"] == reason
    assert result["status"] == status
    assert result["score"] == 0.75
    assert result["recommendation"] == "next"
