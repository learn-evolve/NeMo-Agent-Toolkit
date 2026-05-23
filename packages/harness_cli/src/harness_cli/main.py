"""`harness` CLI entry point.

The `harness` verbs are reimplemented as NAT CLI commands. Each `up`,
`down`, `ingest`, `learn`, `oe`, `skill-eval` subcommand registers
itself into NAT's top-level `nat` click group via the
`nat.cli` pyproject entry-point. The `harness` console-script is a
thin wrapper that mounts those same commands into a familiar group
so existing muscle memory keeps working.

Phase 1c will replace each placeholder body with a real implementation
that calls into `nat.runtime.loader.load_workflow` on the appropriate
workflow YAML under `packages/harness_workflows/<name>/configs/`.
"""

from __future__ import annotations

import sys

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
    def up_cmd(with_motion: bool) -> None:
        """Start the harness: bridge + log-stream + workflows."""
        sys.exit(_phase_1c_stub("up"))

    @cli.command("down")
    def down_cmd() -> None:
        """Tear down the harness cleanly (SIGINT all workers)."""
        sys.exit(_phase_1c_stub("down"))

    @cli.command("ingest")
    @click.argument("trial_dir", required=False)
    def ingest_cmd(trial_dir: str | None) -> None:
        """Convert a finished trial directory to ATIF + push to HF."""
        sys.exit(_phase_1c_stub("ingest"))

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
    def oe_run_cmd(project: str, iterations: int) -> None:
        """Run OE on packages/harness_oe/src/harness_oe/projects/<project>/."""
        sys.exit(_phase_1c_stub("oe run"))

    @cli.command("skill-eval")
    @click.argument("skill_name")
    def skill_eval_cmd(skill_name: str) -> None:
        """Run the per-skill evaluator (_skill_eval) for a single skill."""
        sys.exit(_phase_1c_stub("skill-eval"))
