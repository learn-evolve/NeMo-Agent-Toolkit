"""Bridge router — channel-glob -> dispatch target.

Phase 1b: pure dispatch table (no Redis, no NAT). The Phase 1c
runtime layer ``harness_core.bridge.runtime`` will wrap this with the
actual ``redis.asyncio.PubSub`` loop + NAT ``Workflow.run`` call.

This separation keeps the routing decision pure and unit-testable: the
runtime just asks the router "given channel X, who should I dispatch
to?" and the router returns a list of ``BridgeRoute`` decisions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from harness_core.contracts.routes import RouteRegistry, Target, load_routes
from harness_core.logging import get_logger


@dataclass
class BridgeRoute:
    """One concrete dispatch decision the runtime should execute.

    Attributes:
        target: name of the workflow / subagent to dispatch to.
        mode: dispatch mode mirrored from contracts/routes.yaml.
        channel: the original Redis channel that triggered this route.
        payload: parsed JSON payload of the Redis message.
    """

    target: str
    mode: str
    channel: str
    payload: dict[str, Any]


class BridgeRouter:
    """Apply a RouteRegistry to one Redis message and yield BridgeRoutes.

    Maintains in-process counters for the ``on-streak`` rule and a
    pluggable predicate for ``if-no-plan`` lookups.
    """

    def __init__(
        self,
        registry: RouteRegistry,
        *,
        no_plan_for: callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self.registry = registry
        self._streaks: dict[tuple[str, str], int] = {}
        self._no_plan_for = no_plan_for or (lambda _payload: False)
        self._log = get_logger("harness_core.bridge.router")

    def route(self, channel: str, payload: dict[str, Any]) -> list[BridgeRoute]:
        out: list[BridgeRoute] = []
        for _, targets in self.registry.match(channel):
            for target in targets:
                resolved = self._resolve(channel, target, payload)
                if resolved is not None:
                    out.append(resolved)
        self._log.debug(
            "routed",
            channel=channel,
            n_targets=len(out),
            targets=[r.target for r in out],
        )
        return out

    def _resolve(self, channel: str, target: Target, payload: dict[str, Any]) -> BridgeRoute | None:
        if target.mode == "on-streak" and target.streak is not None:
            key = (channel, target.streak.target)
            self._streaks[key] = self._streaks.get(key, 0) + 1
            if self._streaks[key] < target.streak.count:
                return None
            self._streaks[key] = 0
            return BridgeRoute(target=target.streak.target, mode="direct", channel=channel, payload=payload)
        if target.mode == "if-no-plan":
            if not self._no_plan_for(payload):
                return None
            return BridgeRoute(target=target.name, mode="direct", channel=channel, payload=payload)
        return BridgeRoute(target=target.name, mode=target.mode, channel=channel, payload=payload)


def build_router_from_routes(path: str | None = None) -> BridgeRouter:
    """Load contracts/routes.yaml and return a BridgeRouter."""
    return BridgeRouter(load_routes(path))
