"""harness-evolution — slow-tier Claude agents (planner + consolidator).

Public surface:

- :class:`ClaudePlanner` — streaming pre-trial planner (Anthropic SDK).
- :class:`StubPlanner` — deterministic offline planner used in tests.
- :class:`Consolidator` — streaming post-trial consolidator that writes
  ``summary.md`` / ``proposal.md`` / ``proposal.diff`` incrementally.

See `~/.learning-harness/planning/210-three-llm-orchestration.md` §29 and
`260-streaming.md` §37.1 / §37.5 / §37.6 for the contract.
"""

from __future__ import annotations

from .consolidate import Consolidator, TrialDossier
from .planner_claude import ClaudePlanner, PLAN_EMIT_TOOL
from .planner_stub import StubPlanner

__all__ = [
    "ClaudePlanner",
    "Consolidator",
    "PLAN_EMIT_TOOL",
    "StubPlanner",
    "TrialDossier",
]
