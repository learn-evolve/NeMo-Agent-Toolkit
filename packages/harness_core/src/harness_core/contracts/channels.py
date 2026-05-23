"""Channel registry — loaded from contracts/channels.yaml.

The YAML at repo-root `contracts/channels.yaml` is the single source of
truth for every Redis channel name and payload shape on the bus.
Override the path with HARNESS_CHANNELS_YAML.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class Channel(BaseModel):
    """One entry in channels.yaml."""

    model_config = ConfigDict(extra="allow")

    name: str
    direction: str | None = None
    rate_hz: float | None = None
    payload: dict[str, Any] | None = None
    payload_oneof: list[dict[str, Any]] | None = None
    optional: list[str] | None = None
    purpose: str | None = None


class ChannelRegistry(BaseModel):
    """Parsed channels.yaml — fast lookup by name and glob match."""

    model_config = ConfigDict(extra="forbid")

    channels: list[Channel] = Field(default_factory=list)

    def by_name(self, name: str) -> Channel | None:
        for ch in self.channels:
            if ch.name == name:
                return ch
        return None

    def names(self) -> list[str]:
        return [c.name for c in self.channels]


def _default_channels_path() -> Path:
    """Locate channels.yaml. Prefer env override; else fall back to contracts/."""
    env = os.environ.get("HARNESS_CHANNELS_YAML")
    if env:
        return Path(env)
    # packages/harness_core/src/harness_core/contracts/channels.py -> repo_root is 5 up.
    repo_root = Path(__file__).resolve().parents[5]
    canonical = repo_root / "contracts" / "channels.yaml"
    if canonical.exists():
        return canonical
    raise FileNotFoundError(
        "Could not locate channels.yaml. Set HARNESS_CHANNELS_YAML or restore "
        f"{canonical}."
    )


@lru_cache(maxsize=4)
def load_channels(path: str | os.PathLike[str] | None = None) -> ChannelRegistry:
    """Parse channels.yaml into a typed registry. Cached by resolved path."""
    p = Path(path) if path is not None else _default_channels_path()
    with p.open("rb") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict) or "channels" not in raw:
        raise ValueError(f"{p}: expected top-level 'channels:' list")
    return ChannelRegistry.model_validate(raw)
