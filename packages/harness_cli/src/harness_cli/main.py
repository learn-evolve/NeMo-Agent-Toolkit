"""`harness` CLI entry point. Phase 1 wires real subcommands."""

from __future__ import annotations

import sys

try:
    import click
except ModuleNotFoundError:
    click = None  # type: ignore[assignment]


def _placeholder_main(argv: list[str] | None = None) -> int:
    print(
        "harness CLI is being rewritten on the NAT skeleton.\n"
        "Phase 0 (current): scaffold only.\n"
        "Phase 1 lands: harness up, harness down, harness ingest.\n"
        "Until then, use the previous CLI from `_legacy/bin/harness` or\n"
        "switch back to the production-grade-2026-05-23 branch.",
        file=sys.stderr,
    )
    return 0


if click is None:
    def cli() -> None:  # type: ignore[no-redef]
        sys.exit(_placeholder_main(sys.argv[1:]))
else:
    @click.group()
    @click.version_option(package_name="harness-cli")
    def cli() -> None:
        """Robot continual-learning harness on the NAT skeleton."""

    @cli.command()
    def status() -> None:
        """Print scaffold status. Replaced by `harness up` in Phase 1."""
        _placeholder_main([])
