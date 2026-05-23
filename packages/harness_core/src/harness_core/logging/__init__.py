"""Structured logging for the harness.

Every process in this repo (bridge, workflows, CLI, health daemon)
goes through `configure_logging()` and then uses `get_logger(__name__)`.
The result is:

  - JSON lines to a rotating file under ``state/logs/<process>.log``
    (sized for disk safety; older files compressed).
  - Pretty console output when running interactively.
  - ContextVar binding of ``trial_id``, ``span_id``, ``agent_name``
    so every log line is attributable without ever touching the call
    site (use ``bind_context(trial_id=...)`` in a ``with`` block).
  - Optional mirror to the Redis bus as ``evt.log`` envelopes — opt-in
    via ``configure_logging(bus=...)``; the LogEntry payload validates
    against ``contracts/log_entry.schema.json``.

This is the canonical SINGLE entry point for every package in the
workspace.
"""

from __future__ import annotations

from harness_core.logging.config import (
    bind_context,
    clear_context,
    configure_logging,
    get_log_dir,
    get_logger,
)

__all__ = [
    "bind_context",
    "clear_context",
    "configure_logging",
    "get_logger",
    "get_log_dir",
]
