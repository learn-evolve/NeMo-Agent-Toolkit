"""Deterministic offline planner used by tests and dry-runs.

Produces ``n`` ``TrialSpec`` objects with varied ``object_pose`` conditions.
No network, no model — pure Python.
"""

from __future__ import annotations

import math
from typing import Iterator

from harness_control.ids import new_exp_id, new_trial_id
from harness_control.schemas import TrialSpec


class StubPlanner:
    """Deterministic planner: emits n TrialSpecs with varied object_pose."""

    def __init__(self, *, timeout_s: int = 45) -> None:
        """Hold per-instance defaults; no I/O."""
        self.timeout_s = int(timeout_s)

    def stream_plan(
        self,
        skill: str,
        baseline_version: str,
        intent: str,
        n: int,
        *,
        exp_id: str | None = None,
    ) -> Iterator[TrialSpec]:
        """Yield n TrialSpecs with varied conditions; deterministic by seed."""
        if n <= 0:
            return
        exp = exp_id or new_exp_id()
        for i in range(1, n + 1):
            yield self._spec(skill, baseline_version, intent, exp, i, n)

    def propose(self, skill: str, intent: str, *, n: int = 50) -> list[TrialSpec]:
        """Eager helper mirroring the Spine ``Planner`` Protocol surface."""
        return list(
            self.stream_plan(skill, baseline_version="stub", intent=intent, n=n)
        )

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _spec(
        self,
        skill: str,
        baseline_version: str,
        intent: str,
        exp_id: str,
        i: int,
        n: int,
    ) -> TrialSpec:
        """Build one deterministic TrialSpec at index i (1-indexed) of n."""
        # Sweep object x/y on a unit circle scaled to a small workspace.
        theta = 2.0 * math.pi * (i - 1) / max(1, n)
        radius = 0.05 + 0.10 * ((i - 1) % 5) / 4.0  # 5..15 cm
        x = round(0.30 + radius * math.cos(theta), 4)
        y = round(0.00 + radius * math.sin(theta), 4)
        z = 0.05
        yaw = round(theta, 4)
        return TrialSpec(
            trial_id=new_trial_id(exp_id, i),
            skill=skill,
            skill_version=baseline_version,
            conditions={
                "object_pose": [x, y, z, 0.0, 0.0, yaw],
                "lighting": "ambient" if i % 2 else "dim",
                "distractors": [] if i % 3 else ["mug"],
                "intent_index": i,
                "intent": intent,
            },
            timeout_s=self.timeout_s,
            success_criteria_ref=f"skills/{skill}/success_criteria.py:succeeded",
        )
