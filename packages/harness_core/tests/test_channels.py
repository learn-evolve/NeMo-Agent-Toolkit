"""ChannelRegistry loads the legacy channels.yaml without dropping channels."""

from __future__ import annotations

from harness_core.contracts.channels import load_channels


def test_load_default_includes_critical_channels():
    registry = load_channels()
    names = set(registry.names())
    # Spot-check the channels every consumer depends on.
    for required in [
        "obs.proprio",
        "obs.ready",
        "act.cmd",
        "ctl.task.set",
        "ctl.task.complete",
        "ctl.trial.start",
        "ctl.trial.stop",
        "ctl.trial.result",
        "ctl.plan.amend",
        "ctl.plan.applied",
        "ctl.plan.rejected",
        "ctl.plan.current",
        "evt.log",
        "evt.attempt.failure",
        "evt.attempt.success",
        "evt.postmortem.complete",
        "ctl.voice.command",
        "ctl.voice.task",
        "ctl.voice.feedback",
        "ctl.task.refined",
        "ctl.task.plan",
        "ctl.demo.start",
        "ctl.demo.done",
    ]:
        assert required in names, f"channels.yaml dropped {required}"


def test_by_name_returns_typed_channel():
    registry = load_channels()
    ch = registry.by_name("ctl.plan.amend")
    assert ch is not None
    assert ch.direction == "bus→bus"
    assert ch.purpose is not None and "plan" in ch.purpose.lower()
    # The amend payload is documented inline as a dict literal in channels.yaml.
    assert ch.payload is not None
    assert "trace_id" in ch.payload


def test_load_is_cached():
    a = load_channels()
    b = load_channels()
    assert a is b  # lru_cache hit
