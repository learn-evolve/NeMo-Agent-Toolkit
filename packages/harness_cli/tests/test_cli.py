from __future__ import annotations

import json

from click.testing import CliRunner

import harness_cli.main as cli_main
from harness_cli.main import cli
from harness_registry import RegistryStore


def test_oe_run_command_emits_json_result() -> None:
    runner = CliRunner()

    result = runner.invoke(cli, ["oe", "run", "task_prompt_refine", "--iterations", "0", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["project"] == "task_prompt_refine"
    assert payload["status"] == "seed_evaluated"
    assert payload["metrics"]["combined_score"] >= 0


def test_up_dry_run_and_down_empty_state(tmp_path) -> None:
    skills_root = tmp_path / "skills"
    (skills_root / "log-stream").mkdir(parents=True)
    (skills_root / "log-stream" / "skill.py").write_text("print('log-stream')\n", encoding="utf-8")
    state_dir = tmp_path / "state"
    log_dir = tmp_path / "logs"
    runner = CliRunner()

    up = runner.invoke(
        cli,
        [
            "up",
            "--dry-run",
            "--skills-root",
            str(skills_root),
            "--state-dir",
            str(state_dir),
            "--log-dir",
            str(log_dir),
        ],
    )
    assert up.exit_code == 0, up.output
    assert "log-stream: would_start" in up.output
    assert "narrator: skipped_missing" in up.output

    down = runner.invoke(cli, ["down", "--state-dir", str(state_dir)])
    assert down.exit_code == 0, down.output
    assert "No supervised harness services found." in down.output


def test_ingest_command_writes_atif_json(tmp_path) -> None:
    trial_dir = tmp_path / "trial-002"
    trial_dir.mkdir()
    (trial_dir / "obs.jsonl").write_text(
        json.dumps(
            {
                "ts": 2.5,
                "tier": "low",
                "agent": "obs",
                "event": "obs.ready",
                "trial_id": "trial-002",
                "exp_id": "exp-b",
                "trace_id": None,
                "data": {},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "out.atif.json"
    runner = CliRunner()

    result = runner.invoke(cli, ["ingest", str(trial_dir), "--output", str(output_path), "--json"])

    assert result.exit_code == 0, result.output
    summary = json.loads(result.output)
    assert summary["trial_id"] == "trial-002"
    assert summary["output_path"] == str(output_path.resolve())
    assert json.loads(output_path.read_text(encoding="utf-8"))["trajectory_id"] == "trial-002"


def test_registry_cli_lists_and_retires_rewrites(tmp_path) -> None:
    db_path = tmp_path / "registry.db"
    rewrite = RegistryStore(db_path).add_rewrite(
        trigger_kind="operator",
        trigger_payload_ref="runs/exp/triggers/2.json",
        captured_window_ref="runs/exp/windows/2/",
        artifact_kind="skill",
        artifact_path="/home/jetson1/skills/demo/v2",
        eval_score=0.9,
        status="tested",
    )
    runner = CliRunner()

    listed = runner.invoke(cli, ["registry", "list", "--db", str(db_path), "--status", "tested", "--json"])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.output)[0]["id"] == rewrite.id

    shown = runner.invoke(cli, ["registry", "show", str(rewrite.id), "--db", str(db_path)])
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.output)["artifact_kind"] == "skill"

    retired = runner.invoke(
        cli,
        ["registry", "retire", str(rewrite.id), "--db", str(db_path), "--reason", "manual cleanup"],
    )
    assert retired.exit_code == 0, retired.output
    assert RegistryStore(db_path).get_rewrite(rewrite.id).status == "retired"


def test_skill_eval_run_forwards_to_external_evaluator(monkeypatch) -> None:
    calls: list[tuple[list[str], str]] = []

    def fake_run(args, *, skills_root):
        calls.append((args, str(skills_root)))
        return 0

    monkeypatch.setattr(cli_main, "_run_skill_eval_subprocess", fake_run)
    runner = CliRunner()

    result = runner.invoke(
        cli,
        [
            "skill-eval",
            "run",
            "pick_block",
            "--scenarios",
            "/tmp/scenarios.yaml",
            "--out",
            "/tmp/out",
            "--no-llm",
            "--skills-root",
            "/tmp/skills",
        ],
    )

    assert result.exit_code == 0, result.output
    assert calls == [
        (
            ["run", "pick_block", "--scenarios", "/tmp/scenarios.yaml", "--out", "/tmp/out", "--no-llm"],
            "/tmp/skills",
        )
    ]


def test_skill_eval_list_and_report(tmp_path) -> None:
    run_dir = tmp_path / "_skill_eval" / "pick_block" / "20260523T010203Z"
    run_dir.mkdir(parents=True)
    (run_dir / "report.md").write_text("# report\n\nok\n", encoding="utf-8")
    runner = CliRunner()

    listed = runner.invoke(cli, ["skill-eval", "list", "--runs-root", str(tmp_path / "_skill_eval")])
    assert listed.exit_code == 0, listed.output
    assert "pick_block" in listed.output
    assert "20260523T010203Z" in listed.output

    report = runner.invoke(
        cli,
        ["skill-eval", "report", "pick_block", "20260523T010203Z", "--runs-root", str(tmp_path / "_skill_eval")],
    )
    assert report.exit_code == 0, report.output
    assert "# report" in report.output
