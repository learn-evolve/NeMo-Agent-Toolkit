"""Tests for EventRegistry."""

from __future__ import annotations

import pytest

from harness_core.contracts.events import EventRegistry, load_events


@pytest.fixture(scope="module")
def registry() -> EventRegistry:
    return load_events()


def test_loads_well_known_events(registry: EventRegistry) -> None:
    names = registry.names()
    assert "log.stream.trial_open" in names
    assert "trial.start" in names
    assert "llm.call" in names


def test_event_by_name_returns_data_shape(registry: EventRegistry) -> None:
    ev = registry.by_name("plan.amend.proposed")
    assert ev is not None
    assert "trace_id" in ev.data


def test_extras_round_trip_plan_amend(registry: EventRegistry) -> None:
    # PlanAmend lives at the top level of events.yaml outside the
    # `events:` block; it should round-trip via `extra`.
    assert "PlanAmend" in registry.extra
    pa = registry.extra["PlanAmend"]
    assert pa["type"] == "object"
    assert "trace_id" in pa["properties"]
