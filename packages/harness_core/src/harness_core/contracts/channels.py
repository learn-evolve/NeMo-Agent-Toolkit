"""Channel registry — loaded from the source-of-truth YAML.

In Phase 1 the source is still `_legacy/contracts/channels.yaml`. The
loader resolves the path via the HARNESS_LEGACY_CONTRACTS env var, or
falls back to the path inside the repo so tests work without env setup.

In Phase 2 the canonical copy moves to `contracts/channels.yaml` at the
repo root; until then this module reads the legacy file so producers
and consumers see one truth.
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
    """Locate channels.yaml. Prefer env override; else fall back to _legacy/."""
    env = os.environ.get("HARNESS_CHANNELS_YAML")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[5]
    legacy = repo_root / "_legacy" / "contracts" / "channels.yaml"
    if legacy.exists():
        return legacy
    new = repo_root / "contracts" / "channels.yaml"
    if new.exists():
        return new
    raise FileNotFoundError(
        "Could not locate channels.yaml. Set HARNESS_CHANNELS_YAML or restore "
        f"_legacy/contracts/channels.yaml under {repo_root}."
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
