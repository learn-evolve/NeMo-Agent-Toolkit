"""Tiny CLI plugin point. Downstream agents register subcommands via `@register`.

Usage from an agent module:

    from harness_control.cli import register

    @register("loop", "run")
    def cmd_loop_run(argv: list[str]) -> int:
        ...
        return 0

Then `harness_control.cli.dispatch(["loop", "run", "--bot", "maurice-01"])` resolves to
the registered handler. The Spine ships no commands of its own.
"""

from __future__ import annotations

import sys
from typing import Callable

from .errors import ConfigError

Command = Callable[[list[str]], int]

_REGISTRY: dict[tuple[str, str], Command] = {}


def register(group: str, subcommand: str) -> Callable[[Command], Command]:
    """Decorator: register a CLI handler under (group, subcommand)."""

    def _wrap(fn: Command) -> Command:
        key = (group, subcommand)
        if key in _REGISTRY:
            raise ConfigError(f"cli: duplicate registration for {group} {subcommand}")
        _REGISTRY[key] = fn
        return fn

    return _wrap


def registered() -> list[tuple[str, str]]:
    """Return the sorted list of registered (group, subcommand) keys."""
    return sorted(_REGISTRY.keys())


def dispatch(argv: list[str]) -> int:
    """Invoke the handler for `argv = [group, subcommand, *rest]`; return its exit code."""
    if len(argv) < 2:
        print("usage: harness_control.cli <group> <subcommand> [args...]", file=sys.stderr)
        for g, s in registered():
            print(f"  {g} {s}", file=sys.stderr)
        return 2
    key = (argv[0], argv[1])
    fn = _REGISTRY.get(key)
    if fn is None:
        print(f"unknown command: {argv[0]} {argv[1]}", file=sys.stderr)
        return 2
    return int(fn(argv[2:]))


def _clear_for_tests() -> None:
    """Clear the registry; used by tests so they don't collide."""
    _REGISTRY.clear()
