"""Round-trip tests for RouteRegistry against contracts/routes.yaml."""

from __future__ import annotations

import pytest

from harness_core.contracts.routes import RouteRegistry, Target, load_routes


@pytest.fixture(scope="module")
def registry() -> RouteRegistry:
    return load_routes()


def test_loads_canonical_routes(registry: RouteRegistry) -> None:
    assert registry.routes
    # Spot-check well-known routes from contracts/routes.yaml.
    patterns = {r.pattern for r in registry.routes}
    assert "obs.*" in patterns
    assert "act.*" in patterns
    assert "evt.log" in patterns
    assert "ctl.trial.start" in patterns


def test_obs_routes_to_log_stream(registry: RouteRegistry) -> None:
    matches = registry.match("obs.proprio")
    flat = [t.name for _route, targets in matches for t in targets]
    assert "log-stream" in flat


def test_buffer_target_parses(registry: RouteRegistry) -> None:
    matches = registry.match("evt.log")
    buffer_targets = [
        t for _route, targets in matches for t in targets if t.mode == "buffer"
    ]
    assert buffer_targets, "expected a :buffer target on evt.log"


def test_streak_target_parses(registry: RouteRegistry) -> None:
    matches = registry.match("evt.attempt.failure")
    streak_targets = [
        t for _route, targets in matches for t in targets if t.mode == "on-streak"
    ]
    assert streak_targets, "expected an on-streak target on evt.attempt.failure"
    assert streak_targets[0].streak is not None
    assert streak_targets[0].streak.count >= 1


def test_spawn_target_round_trip() -> None:
    t = Target.parse("spawn:my-agent")
    assert t.mode == "spawn"
    assert t.name == "my-agent"


def test_caches_loader() -> None:
    a = load_routes()
    b = load_routes()
    assert a is b
