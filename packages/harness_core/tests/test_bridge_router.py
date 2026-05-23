"""Tests for the bridge router (pure dispatch table)."""

from __future__ import annotations

from harness_core.bridge.router import BridgeRouter, build_router_from_routes
from harness_core.contracts.routes import Route, RouteRegistry, Target


def test_routes_obs_to_log_stream() -> None:
    router = build_router_from_routes()
    decisions = router.route("obs.proprio", {"x": 0.0})
    targets = [d.target for d in decisions]
    assert "log-stream" in targets


def test_streak_triggers_only_on_threshold() -> None:
    registry = RouteRegistry(
        routes=[
            Route(
                pattern="evt.test.streak",
                targets=[
                    Target(
                        name="dummy",
                        mode="on-streak",
                        streak={"count": 3, "target": "dummy"},  # type: ignore[arg-type]
                    )
                ],
            )
        ]
    )
    router = BridgeRouter(registry)
    payload = {"k": "v"}
    assert router.route("evt.test.streak", payload) == []
    assert router.route("evt.test.streak", payload) == []
    decisions = router.route("evt.test.streak", payload)
    assert len(decisions) == 1
    assert decisions[0].target == "dummy"
    # After firing, the counter resets.
    assert router.route("evt.test.streak", payload) == []


def test_if_no_plan_gates_on_predicate() -> None:
    registry = RouteRegistry(
        routes=[
            Route(
                pattern="ctl.trial.start",
                targets=[
                    Target(
                        name="planner",
                        mode="if-no-plan",
                        if_no_plan={"target": "planner"},  # type: ignore[arg-type]
                    )
                ],
            )
        ]
    )
    has_plan = BridgeRouter(registry, no_plan_for=lambda _p: False)
    no_plan = BridgeRouter(registry, no_plan_for=lambda _p: True)
    assert has_plan.route("ctl.trial.start", {}) == []
    decisions = no_plan.route("ctl.trial.start", {})
    assert len(decisions) == 1
    assert decisions[0].target == "planner"
