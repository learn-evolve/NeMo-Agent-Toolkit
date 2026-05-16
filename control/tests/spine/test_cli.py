"""CLI register + dispatch flow."""

from __future__ import annotations

import pytest

from harness_control.cli import _clear_for_tests, dispatch, register, registered
from harness_control.errors import ConfigError


@pytest.fixture(autouse=True)
def _clean_registry():
    """Reset the CLI registry around every test."""
    _clear_for_tests()
    yield
    _clear_for_tests()


def test_register_and_dispatch_invokes_handler() -> None:
    """A registered handler is called with the trailing args."""
    captured: list[list[str]] = []

    @register("loop", "run")
    def cmd(argv: list[str]) -> int:
        captured.append(argv)
        return 7

    rc = dispatch(["loop", "run", "--bot", "maurice-01"])
    assert rc == 7
    assert captured == [["--bot", "maurice-01"]]
    assert ("loop", "run") in registered()


def test_duplicate_registration_raises() -> None:
    """Registering the same (group, subcommand) twice raises ConfigError."""

    @register("a", "b")
    def _a(argv: list[str]) -> int:
        return 0

    with pytest.raises(ConfigError):

        @register("a", "b")
        def _b(argv: list[str]) -> int:
            return 0


def test_unknown_command_returns_2(capsys: pytest.CaptureFixture[str]) -> None:
    """Dispatching an unregistered command prints a usage line and returns 2."""
    rc = dispatch(["nope", "missing"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "unknown command" in err


def test_too_few_args_prints_usage(capsys: pytest.CaptureFixture[str]) -> None:
    """A bare dispatch() with no group/subcommand prints the help block."""
    rc = dispatch([])
    assert rc == 2
    err = capsys.readouterr().err
    assert "usage:" in err
