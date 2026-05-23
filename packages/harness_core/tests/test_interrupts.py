"""Tests for InterruptLevels round-trip + lookup helpers."""

from __future__ import annotations

from harness_core.contracts.interrupts import InterruptLevels, load_interrupts


def test_loads_levels() -> None:
    levels: InterruptLevels = load_interrupts()
    assert len(levels.levels) >= 5
    assert levels.by_name("HARDWARE_FAULT") is not None
    assert levels.by_level(0).name == "HARDWARE_FAULT"


def test_decel_profiles_present() -> None:
    levels = load_interrupts()
    assert "brake_max" in levels.decel_profiles
    assert levels.decel_profiles["brake_max"].duration_ms == 0


def test_exit_modes_present() -> None:
    levels = load_interrupts()
    for code in ("H", "R", "S", "A"):
        assert code in levels.exit_modes
