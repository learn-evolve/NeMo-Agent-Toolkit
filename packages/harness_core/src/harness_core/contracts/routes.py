"""Route registry — channel-glob -> target dispatcher.

Wire-compatible with contracts/routes.yaml. The bridge consults this
to decide which workflows / in-process targets receive each Redis
message.

Target encoding (matches the legacy low-ingest semantics):

    "agent"                            in-process call
    "agent:buffer"                     append payload to rolling buffer
    "spawn:agent"                      ensure agent is spawned (subprocess)
    {"on-streak": {"count": int, "target": str}}
                                        invoke target after N consecutive matches
    {"if-no-plan": "agent"}             invoke only when runs/plans/<exp>.json absent
"""

from __future__ import annotations

import fnmatch
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StreakTarget(BaseModel):
    """`on-streak: {count: N, target: agent}` — fires once per streak."""

    model_config = ConfigDict(extra="forbid")
    count: int = Field(..., ge=1)
    target: str


class IfNoPlanTarget(BaseModel):
    """`if-no-plan: agent` — fires only when runs/plans/<exp>.json is absent."""

    model_config = ConfigDict(extra="forbid")
    target: str


class Target(BaseModel):
    """One parsed target entry under a route.

    The on-the-wire YAML accepts a few shapes; this normalizes them.
    """

    model_config = ConfigDict(extra="forbid")
    name: str
    mode: str = Field(
        ..., description="One of: direct | buffer | spawn | on-streak | if-no-plan"
    )
    streak: StreakTarget | None = None
    if_no_plan: IfNoPlanTarget | None = None

    @classmethod
    def parse(cls, raw: Any) -> Target:
        if isinstance(raw, str):
            if raw.startswith("spawn:"):
                return cls(name=raw.split(":", 1)[1], mode="spawn")
            if ":buffer" in raw:
                return cls(name=raw.split(":", 1)[0], mode="buffer")
            return cls(name=raw, mode="direct")
        if isinstance(raw, dict):
            if "on-streak" in raw:
                s = StreakTarget(**raw["on-streak"])
                return cls(name=s.target, mode="on-streak", streak=s)
            if "if-no-plan" in raw:
                value = raw["if-no-plan"]
                # YAML shape is `if-no-plan: agent_name`, value is the agent string.
                ifnp = IfNoPlanTarget(target=value)
                return cls(name=ifnp.target, mode="if-no-plan", if_no_plan=ifnp)
        raise ValueError(f"Cannot parse route target: {raw!r}")


class Route(BaseModel):
    """A channel-glob -> ordered list of targets."""

    model_config = ConfigDict(extra="forbid")
    pattern: str
    targets: list[Target]


class RouteRegistry(BaseModel):
    """Whole routes.yaml as Pydantic + match helper."""

    model_config = ConfigDict(extra="forbid")
    routes: list[Route]

    @model_validator(mode="after")
    def _no_empty_targets(self) -> RouteRegistry:
        for r in self.routes:
            if not r.targets:
                raise ValueError(f"Route {r.pattern} has no targets")
        return self

    def match(self, channel: str) -> list[tuple[Route, list[Target]]]:
        """Return every route whose glob matches `channel`, in YAML order."""
        out: list[tuple[Route, list[Target]]] = []
        for route in self.routes:
            if fnmatch.fnmatchcase(channel, route.pattern):
                out.append((route, list(route.targets)))
        return out


def _default_routes_path() -> Path:
    env = os.environ.get("HARNESS_ROUTES_YAML")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[5]
    canonical = repo_root / "contracts" / "routes.yaml"
    if canonical.exists():
        return canonical
    raise FileNotFoundError(
        f"Could not locate routes.yaml. Set HARNESS_ROUTES_YAML or restore {canonical}."
    )


@lru_cache(maxsize=4)
def load_routes(path: str | os.PathLike[str] | None = None) -> RouteRegistry:
    file = Path(path) if path is not None else _default_routes_path()
    raw = yaml.safe_load(file.read_text()) or {}
    block = raw.get("routes", {}) or {}
    routes: list[Route] = []
    for pattern, target_list in block.items():
        parsed = [Target.parse(t) for t in (target_list or [])]
        routes.append(Route(pattern=pattern, targets=parsed))
    return RouteRegistry(routes=routes)
