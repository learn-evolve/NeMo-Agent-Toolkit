"""`harness` CLI entry point.

The `harness` verbs are reimplemented as NAT CLI commands. Each `up`,
`down`, `ingest`, `learn`, `oe`, `skill-eval` subcommand registers
itself into NAT's top-level `nat` click group via the
`nat.cli` pyproject entry-point. The `harness` console-script is a
thin wrapper that mounts those same commands into a familiar group
so existing muscle memory keeps working.

Long-running robot verbs are still thin process boundaries, but commands
with local deterministic implementations run directly from here.
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    import click
except ModuleNotFoundError:
    click = None  # type: ignore[assignment]


def _phase_1c_stub(verb: str) -> int:
    print(
        f"`harness {verb}` lands in Phase 1c.\n"
        "For now run the robot from the production-grade-2026-05-23 branch.",
        file=sys.stderr,
    )
    return 1


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_SKILLS_ROOT = Path.home() / "skills"


def _skill_eval_script(skills_root: Path = DEFAULT_SKILLS_ROOT) -> Path:
    return skills_root / "_skill_eval" / "skill.py"


def _run_skill_eval_subprocess(args: list[str], *, skills_root: Path = DEFAULT_SKILLS_ROOT) -> int:
    import subprocess

    script = _skill_eval_script(skills_root)
    if not script.exists():
        raise FileNotFoundError(f"_skill_eval entrypoint not found: {script}")
    completed = subprocess.run([sys.executable, str(script), *args], cwd=str(REPO_ROOT), check=False)
    return int(completed.returncode)


if click is None:

    def cli() -> None:  # type: ignore[no-redef]
        sys.exit(_phase_1c_stub("(any verb)"))

else:

    @click.group()
    @click.version_option(package_name="harness-cli")
    def cli() -> None:
        """Robot continual-learning harness on the NAT skeleton."""

    @cli.command("up")
    @click.option("--with-motion", is_flag=True, help="Also bring up maurice_bringup arm stack.")
    @click.option("--dry-run", is_flag=True, help="Show what would be started without spawning processes.")
    @click.option("--state-dir", type=click.Path(file_okay=False, path_type=str), default=None)
    @click.option("--log-dir", type=click.Path(file_okay=False, path_type=str), default=None)
    @click.option("--skills-root", type=click.Path(file_okay=False, path_type=str), default=None)
    def up_cmd(with_motion: bool, dry_run: bool, state_dir: str | None, log_dir: str | None, skills_root: str | None) -> None:
        """Start the harness: bridge + log-stream + workflows."""
        from harness_cli.services import (
            DEFAULT_LOG_DIR,
            DEFAULT_SKILLS_ROOT,
            DEFAULT_STATE_DIR,
            service_specs,
            start_services,
        )

        results = start_services(
            service_specs(with_motion=with_motion),
            state_dir=Path(state_dir) if state_dir else DEFAULT_STATE_DIR,
            log_dir=Path(log_dir) if log_dir else DEFAULT_LOG_DIR,
            skills_root=Path(skills_root) if skills_root else DEFAULT_SKILLS_ROOT,
            dry_run=dry_run,
        )
        for result in results:
            suffix = f" pid={result.pid}" if result.pid is not None else ""
            click.echo(f"{result.name}: {result.status}{suffix}")
        if any(result.status == "missing_required" for result in results):
            sys.exit(1)

    @cli.command("down")
    @click.option("--state-dir", type=click.Path(file_okay=False, path_type=str), default=None)
    @click.option("--timeout", "timeout_s", type=float, default=5.0, show_default=True)
    def down_cmd(state_dir: str | None, timeout_s: float) -> None:
        """Tear down the harness cleanly (SIGINT all workers)."""
        from harness_cli.services import DEFAULT_STATE_DIR, stop_services

        results = stop_services(
            state_dir=Path(state_dir) if state_dir else DEFAULT_STATE_DIR,
            timeout_s=timeout_s,
        )
        if not results:
            click.echo("No supervised harness services found.")
            return
        for result in results:
            suffix = f" pid={result.pid}" if result.pid is not None else ""
            click.echo(f"{result.name}: {result.status}{suffix}")

    @cli.command("ingest")
    @click.argument("trial_dir", required=False)
    @click.option("--output", type=click.Path(dir_okay=False, path_type=str), default=None)
    @click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of a summary.")
    def ingest_cmd(trial_dir: str | None, output: str | None, as_json: bool) -> None:
        """Convert a finished trial directory to ATIF + push to HF."""
        import json as _json
        from pathlib import Path

        from harness_eval import ingest_trial_dir

        if trial_dir is None:
            raise click.UsageError("TRIAL_DIR is required")
        try:
            result = ingest_trial_dir(Path(trial_dir), output_path=Path(output) if output else None)
        except Exception as exc:
            raise click.ClickException(str(exc)) from exc
        if as_json:
            click.echo(_json.dumps(result.to_dict(), indent=2, sort_keys=True))
        else:
            click.echo(f"trial_id: {result.trial_id}")
            click.echo(f"output: {result.output_path}")
            click.echo(f"jsonl_files: {len(result.jsonl_files)}")
            click.echo(f"bus_msg_count: {result.bus_msg_count}")
            click.echo(f"frame_count: {result.frame_count}")

    @cli.command("learn")
    def learn_cmd() -> None:
        """Run a continual-learning loop (trial -> postmortem -> promotion)."""
        sys.exit(_phase_1c_stub("learn"))

    @cli.group("oe")
    def oe_grp() -> None:
        """OpenEvolve project operations."""

    @oe_grp.command("run")
    @click.argument("project")
    @click.option("--iterations", default=5, show_default=True)
    @click.option("--no-shim", is_flag=True, help="Accepted for compatibility; local OE is deterministic.")
    @click.option("--json", "as_json", is_flag=True, help="Emit the result artifact as JSON.")
    def oe_run_cmd(project: str, iterations: int, no_shim: bool, as_json: bool) -> None:
        """Run OE on packages/harness_oe/src/harness_oe/projects/<project>/."""
        import json as _json

        from harness_oe import run_project

        try:
            result = run_project(project, iterations=iterations)
        except Exception as exc:
            raise click.ClickException(str(exc)) from exc

        payload = result.to_dict()
        if as_json:
            click.echo(_json.dumps(payload, indent=2, sort_keys=True))
        else:
            click.echo(f"project: {result.project}")
            click.echo(f"status: {result.status}")
            click.echo(f"run_dir: {result.run_dir}")
            if result.metrics:
                click.echo("metrics:")
                for key, value in sorted(result.metrics.items()):
                    click.echo(f"  {key}: {value}")

    @cli.group("skill-eval")
    def skill_eval_cmd() -> None:
        """Run and inspect per-skill evaluator artifacts."""

    @skill_eval_cmd.command("run")
    @click.argument("skill_name")
    @click.option("--scenarios", type=click.Path(dir_okay=False, path_type=str), default=None)
    @click.option("--out", "out_dir", type=click.Path(file_okay=False, path_type=str), default=None)
    @click.option("--no-llm", is_flag=True, help="Forward deterministic-only scoring to _skill_eval.")
    @click.option(
        "--skills-root",
        type=click.Path(file_okay=False, path_type=str),
        default=None,
        help="Override HARNESS_SKILLS_ROOT for tests or alternate skill trees.",
    )
    def skill_eval_run_cmd(
        skill_name: str,
        scenarios: str | None,
        out_dir: str | None,
        no_llm: bool,
        skills_root: str | None,
    ) -> None:
        """Run _skill_eval against one skill."""
        args = ["run", skill_name]
        if scenarios:
            args.extend(["--scenarios", scenarios])
        if out_dir:
            args.extend(["--out", out_dir])
        if no_llm:
            args.append("--no-llm")
        try:
            code = _run_skill_eval_subprocess(
                args,
                skills_root=Path(skills_root) if skills_root else DEFAULT_SKILLS_ROOT,
            )
        except Exception as exc:
            raise click.ClickException(str(exc)) from exc
        sys.exit(code)

    @skill_eval_cmd.command("list")
    @click.option("--runs-root", type=click.Path(file_okay=False, path_type=str), default=None)
    def skill_eval_list_cmd(runs_root: str | None) -> None:
        """List completed _skill_eval runs."""
        root = Path(runs_root) if runs_root else REPO_ROOT / "runs" / "_skill_eval"
        if not root.exists():
            click.echo("No skill eval runs found.")
            return
        rows: list[tuple[str, str, Path]] = []
        for skill_dir in sorted(path for path in root.iterdir() if path.is_dir()):
            for run_dir in sorted((path for path in skill_dir.iterdir() if path.is_dir()), reverse=True):
                rows.append((skill_dir.name, run_dir.name, run_dir))
        if not rows:
            click.echo("No skill eval runs found.")
            return
        for skill, ts, run_dir in rows:
            click.echo(f"{skill:<24} {ts:<20} {run_dir}")

    @skill_eval_cmd.command("report")
    @click.argument("skill_name")
    @click.argument("timestamp")
    @click.option("--runs-root", type=click.Path(file_okay=False, path_type=str), default=None)
    def skill_eval_report_cmd(skill_name: str, timestamp: str, runs_root: str | None) -> None:
        """Print report.md for a past _skill_eval run."""
        root = Path(runs_root) if runs_root else REPO_ROOT / "runs" / "_skill_eval"
        report = root / skill_name / timestamp / "report.md"
        if not report.exists():
            raise click.ClickException(f"report not found: {report}")
        click.echo(report.read_text(encoding="utf-8", errors="replace"))

    @cli.group("evaluate")
    def evaluate_grp() -> None:
        """Record lightweight live-evaluation checkpoints for BT trials."""

    def _publish_eval_event(event: str, payload: dict) -> None:
        import json as _json
        import os
        import time

        payload = {"ts": time.time(), **payload}
        out_dir = REPO_ROOT / "state" / "eval"
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(_json.dumps({"event": event, **payload}, separators=(",", ":")) + "\n")
        try:
            import redis  # type: ignore

            r = redis.Redis.from_url(
                os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0"),
                decode_responses=True,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
            )
            r.publish("evt.log", _json.dumps({
                "ts": payload["ts"],
                "tier": "low",
                "agent": "harness-evaluate",
                "event": event,
                "level": "info",
                "data": payload,
            }, separators=(",", ":")))
        except Exception:
            pass

    @evaluate_grp.command("capture")
    @click.option("--stage", required=True)
    @click.option("--step", required=True)
    def evaluate_capture_cmd(stage: str, step: str) -> None:
        """Capture a stage marker for the active BT attempt."""
        _publish_eval_event("evaluate.capture", {"stage": stage, "step": step})
        click.echo(f"captured {stage}/{step}")

    @evaluate_grp.command("finalize")
    def evaluate_finalize_cmd() -> None:
        """Finalize the lightweight live-evaluation manifest."""
        _publish_eval_event("evaluate.finalize", {"status": "ok"})
        click.echo("evaluation finalized")

    @cli.group("registry")
    def registry_grp() -> None:
        """Inspect and maintain the rewrite registry."""

    @registry_grp.command("init")
    @click.option("--db", "db_path", type=click.Path(dir_okay=False, path_type=str), default=None)
    def registry_init_cmd(db_path: str | None) -> None:
        """Create the SQLite registry schema."""
        from pathlib import Path

        from harness_registry import DEFAULT_DB_PATH, RegistryStore

        path = Path(db_path) if db_path else DEFAULT_DB_PATH
        RegistryStore(path).initialize()
        click.echo(str(path))

    @registry_grp.command("list")
    @click.option("--status", type=click.Choice(["proposed", "tested", "promoted", "rejected", "retired"]), default=None)
    @click.option("--artifact", "artifact_kind", type=click.Choice(["tree", "skill", "prompt"]), default=None)
    @click.option("--limit", type=int, default=100, show_default=True)
    @click.option("--db", "db_path", type=click.Path(dir_okay=False, path_type=str), default=None)
    @click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of a table.")
    def registry_list_cmd(
        status: str | None,
        artifact_kind: str | None,
        limit: int,
        db_path: str | None,
        as_json: bool,
    ) -> None:
        """List rewrite proposals."""
        import json as _json
        from pathlib import Path

        from harness_registry import DEFAULT_DB_PATH, RegistryStore, rewrites_to_dicts

        path = Path(db_path) if db_path else DEFAULT_DB_PATH
        rewrites = RegistryStore(path).list_rewrites(status=status, artifact_kind=artifact_kind, limit=limit)
        if as_json:
            click.echo(_json.dumps(rewrites_to_dicts(rewrites), indent=2, sort_keys=True))
            return
        if not rewrites:
            click.echo("No rewrites found.")
            return
        for rewrite in rewrites:
            click.echo(
                f"{rewrite.id:<5} {rewrite.status:<8} {rewrite.artifact_kind:<6} "
                f"{rewrite.eval_score if rewrite.eval_score is not None else '-':<8} {rewrite.artifact_path}"
            )

    @registry_grp.command("show")
    @click.argument("rewrite_id", type=int)
    @click.option("--db", "db_path", type=click.Path(dir_okay=False, path_type=str), default=None)
    def registry_show_cmd(rewrite_id: int, db_path: str | None) -> None:
        """Show one rewrite proposal as JSON."""
        import json as _json
        from pathlib import Path

        from harness_registry import DEFAULT_DB_PATH, RegistryStore

        path = Path(db_path) if db_path else DEFAULT_DB_PATH
        try:
            rewrite = RegistryStore(path).get_rewrite(rewrite_id)
        except KeyError as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(_json.dumps(rewrite.to_dict(), indent=2, sort_keys=True))

    @registry_grp.command("retire")
    @click.argument("rewrite_id", type=int)
    @click.option("--reason", default=None, help="Audit note for the retirement.")
    @click.option("--db", "db_path", type=click.Path(dir_okay=False, path_type=str), default=None)
    def registry_retire_cmd(rewrite_id: int, reason: str | None, db_path: str | None) -> None:
        """Mark a rewrite as retired."""
        from pathlib import Path

        from harness_registry import DEFAULT_DB_PATH, RegistryStore

        path = Path(db_path) if db_path else DEFAULT_DB_PATH
        try:
            rewrite = RegistryStore(path).retire_rewrite(rewrite_id, reason=reason)
        except KeyError as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"retired rewrite {rewrite.id}")

    @cli.command("health")
    @click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of a table.")
    @click.option("--include", multiple=True, help="Only run these named checks.")
    @click.option("--exclude", multiple=True, help="Skip these named checks.")
    def health_cmd(as_json: bool, include: tuple[str, ...], exclude: tuple[str, ...]) -> None:
        """Run all registered harness_core.health checks and print the result.

        Exit code:
            0 - overall ok
            1 - overall warn / skipped (degraded)
            2 - overall fail / error (down)
        """
        import asyncio
        import json as _json

        from harness_core.health import run_all

        report = asyncio.run(
            run_all(include=list(include) or None, exclude=list(exclude) or None)
        )
        if as_json:
            click.echo(_json.dumps(report.model_dump(), indent=2, sort_keys=True))
        else:
            _colour = {
                "ok": "green",
                "warn": "yellow",
                "fail": "red",
                "error": "red",
                "skipped": "blue",
            }
            for r in report.checks:
                tag = click.style(f"{r.status.upper():<7}", fg=_colour.get(r.status, "white"))
                click.echo(f"  {tag} {r.name:<20} {r.summary} ({r.elapsed_s * 1000:.0f} ms)")
            overall = click.style(report.overall.upper(), bold=True)
            click.echo(f"\n  overall: {overall}")
        exit_code = {"ok": 0, "warn": 1, "skipped": 1, "fail": 2, "error": 2}[report.overall]
        sys.exit(exit_code)
