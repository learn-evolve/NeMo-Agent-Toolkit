"""Versioned prompt bundles for the slow-tier Claude agents.

Each ``*_v<N>.py`` module exports ``SYSTEM`` and a ``user(...)`` callable so
that bumps to v2 are explicit at the import site.
"""

from __future__ import annotations

from . import consolidator_v1, planner_v1

__all__ = ["consolidator_v1", "planner_v1"]
