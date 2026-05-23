"""Tests for the health-check registry + runner."""

from __future__ import annotations

import asyncio

import pytest

from harness_core import health
from harness_core.health.registry import (
    HealthCheckCtx,
    HealthResult,
    register_check,
    run_all,
    run_heartbeat,
)


@pytest.mark.asyncio
async def test_builtin_checks_register() -> None:
    names = set(health.list_checks())
    # Confirm every category the user called out is present.
    for needed in (
        "redis",
        "llm_shim_high",
        "llm_shim_mid",
        "llm_shim_low",
        "disk_free",
        "log_dir_write",
        "contracts_load",
    ):
        assert needed in names, f"missing builtin check: {needed}"


@pytest.mark.asyncio
async def test_run_all_returns_health_report() -> None:
    report = await run_all(
        HealthCheckCtx(process="test"),
        include=["contracts_load", "disk_free", "log_dir_write"],
    )
    assert report.process == "test"
    assert len(report.checks) == 3
    statuses = {r.name: r.status for r in report.checks}
    assert statuses["contracts_load"] == "ok"
    assert statuses["log_dir_write"] == "ok"
    # disk_free may be warn on small partitions but it must not error.
    assert statuses["disk_free"] in {"ok", "warn", "fail"}


@pytest.mark.asyncio
async def test_check_exceptions_are_captured() -> None:
    @register_check("__boom__")
    async def _boom(_ctx: HealthCheckCtx) -> HealthResult:
        raise RuntimeError("nope")

    try:
        report = await run_all(include=["__boom__"])
        boom = next(r for r in report.checks if r.name == "__boom__")
        assert boom.status == "error"
        assert "nope" in boom.summary
        assert "traceback" in boom.details
    finally:
        # cleanup the test registry entry so other tests are pristine
        from harness_core.health.registry import _REGISTRY

        _REGISTRY.pop("__boom__", None)


@pytest.mark.asyncio
async def test_heartbeat_publishes_then_stops() -> None:
    published: list[tuple[str, dict]] = []

    def publish(channel: str, payload: dict) -> None:
        published.append((channel, payload))

    stop = asyncio.Event()

    async def driver() -> None:
        await asyncio.sleep(0.25)
        stop.set()

    await asyncio.gather(
        run_heartbeat(
            publish,
            interval_s=0.1,
            process="test",
            channel="evt.health.report",
            stop_event=stop,
        ),
        driver(),
    )
    assert published, "heartbeat published nothing"
    chan, payload = published[0]
    assert chan == "evt.health.report"
    assert payload["process"] == "test"
    assert payload["overall"] in {"ok", "warn", "fail", "error", "skipped"}
