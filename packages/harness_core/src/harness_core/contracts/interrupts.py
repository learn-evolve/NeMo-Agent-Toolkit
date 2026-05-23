"""Interrupt levels — contracts/interrupt_levels.yaml as Pydantic.

Lower level = more urgent. The behavior-tree-runner and ROS bridge
consult this to decide deceleration profile, exit mode, and per-trial
budgets for each interrupt.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

ExitMode = Literal["H", "R", "S", "A"]  # halt / retreat / settle / autonomous


class InterruptLevel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int = Field(..., ge=0)
    name: str
    exit: ExitMode
    decel: str
    desc: str


class DecelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_ms: int = Field(..., ge=0)
    description: str


class InterruptLevels(BaseModel):
    """Full contents of interrupt_levels.yaml."""

    model_config = ConfigDict(extra="forbid")
    levels: list[InterruptLevel]
    exit_modes: dict[str, str]
    decel_profiles: dict[str, DecelProfile]
    dedup_window_ms: int
    per_trial_budget: dict[str, int]

    def by_level(self, level: int) -> InterruptLevel | None:
        for lvl in self.levels:
            if lvl.level == level:
                return lvl
        return None

    def by_name(self, name: str) -> InterruptLevel | None:
        for lvl in self.levels:
            if lvl.name == name:
                return lvl
        return None


def _default_interrupts_path() -> Path:
    env = os.environ.get("HARNESS_INTERRUPTS_YAML")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[5]
    canonical = repo_root / "contracts" / "interrupt_levels.yaml"
    if canonical.exists():
        return canonical
    raise FileNotFoundError(
        f"Could not locate interrupt_levels.yaml. Set HARNESS_INTERRUPTS_YAML or restore {canonical}."
    )


@lru_cache(maxsize=4)
def load_interrupts(path: str | os.PathLike[str] | None = None) -> InterruptLevels:
    file = Path(path) if path is not None else _default_interrupts_path()
    raw = yaml.safe_load(file.read_text()) or {}
    levels = [InterruptLevel(level=int(k), **v) for k, v in (raw.get("levels") or {}).items()]
    decel = {k: DecelProfile(**v) for k, v in (raw.get("decel_profiles") or {}).items()}
    return InterruptLevels(
        levels=sorted(levels, key=lambda x: x.level),
        exit_modes=raw.get("exit_modes", {}),
        decel_profiles=decel,
        dedup_window_ms=int(raw.get("dedup_window_ms", 100)),
        per_trial_budget={str(k): int(v) for k, v in (raw.get("per_trial_budget") or {}).items()},
    )
