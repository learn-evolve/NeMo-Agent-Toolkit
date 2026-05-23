"""Event registry — evt.log event name -> declared payload shape.

Wire-compatible with contracts/events.yaml. Each entry describes the
shape of the `data` field of one named `evt.log` event. The shape is
intentionally loose (mixed YAML conventions like `"int?"`, `"str?"`,
inline `{...}` dicts), so we model it as opaque dicts rather than a
strict Pydantic schema per event.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict


class EventShape(BaseModel):
    """One named event's declared data shape (advisory)."""

    model_config = ConfigDict(extra="forbid")
    name: str
    data: dict[str, Any]


class EventRegistry(BaseModel):
    """All evt.log event names + advisory data shapes from events.yaml.

    Also holds top-level non-`events` blocks (e.g. PlanAmend) verbatim
    under `extra` so consumers can validate against them directly.
    """

    model_config = ConfigDict(extra="forbid")
    events: list[EventShape]
    extra: dict[str, Any]

    def names(self) -> set[str]:
        return {e.name for e in self.events}

    def by_name(self, name: str) -> EventShape | None:
        for e in self.events:
            if e.name == name:
                return e
        return None


def _default_events_path() -> Path:
    env = os.environ.get("HARNESS_EVENTS_YAML")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[5]
    canonical = repo_root / "contracts" / "events.yaml"
    if canonical.exists():
        return canonical
    raise FileNotFoundError(
        f"Could not locate events.yaml. Set HARNESS_EVENTS_YAML or restore {canonical}."
    )


@lru_cache(maxsize=4)
def load_events(path: str | os.PathLike[str] | None = None) -> EventRegistry:
    file = Path(path) if path is not None else _default_events_path()
    raw = yaml.safe_load(file.read_text()) or {}
    events_block = raw.pop("events", {}) or {}
    events = [EventShape(name=name, data=(spec or {}).get("data", {})) for name, spec in events_block.items()]
    return EventRegistry(events=events, extra=raw)
