"""LogEntry — the universal envelope for every evt.log emission.

Wire-compatible with _legacy/contracts/log_entry.schema.json. Producers
emit this shape; log-stream is the only writer to disk (per the legacy
contract; the new harness_core.logging module preserves that
invariant).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Tier = Literal["low", "mid", "high"]


class LogEntry(BaseModel):
    """Standardized envelope for evt.log.

    Wire shape is fixed by _legacy/contracts/log_entry.schema.json;
    extra fields are rejected to keep producers honest.
    """

    model_config = ConfigDict(extra="forbid")

    ts: float = Field(..., description="Unix epoch seconds, microsecond precision.")
    tier: Tier
    agent: str = Field(..., description="Skill or agent name (e.g. low-ingest, mid-corrector, high-planner).")
    event: str = Field(..., description="Dotted event name from events.yaml.")
    trial_id: str | None = Field(default=None, description="Active trial id, or null outside a trial.")
    exp_id: str | None = Field(default=None)
    trace_id: str | None = Field(default=None, description="Threads a mid/high decision to its low-tier application.")
    data: dict[str, Any] = Field(default_factory=dict, description="Event-specific payload.")
