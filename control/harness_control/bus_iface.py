"""Public re-export of the Bus Protocol. Agents import from here so that the
concrete redis implementation (agent 1) and the in-memory test bus (testing.py)
both satisfy the same interface."""

from __future__ import annotations

from .contracts import Bus

__all__ = ["Bus"]
