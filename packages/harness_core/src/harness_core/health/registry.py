"""Registry of health checks + execution loop.

Checks are async callables `(ctx) -> HealthResult`. Registration is a
side-effect of importing the module that defines the check, so
ordering matters: ``harness_core.health`` imports
``harness_core.health.checks`` for the builtins.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import socket
import time
import traceback
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from harness_core.logging import get_logger

HealthStatus = Literal["ok", "warn", "fail", "error", "skipped"]


class HealthCheckCtx(BaseModel):
    """Per-invocation context passed to every check."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    process: str = "harness"
    deadline_s: float = Field(default=5.0, gt=0)
    hostname: str = Field(default_factory=lambda: socket.gethostname())
    extra: dict[str, Any] = Field(default_factory=dict)


class HealthResult(BaseModel):
    """One check's result. Wire-stable; publishes via evt.health.report."""

    model_config = ConfigDict(extra="forbid")
    name: str
    status: HealthStatus
    summary: str = ""
    elapsed_s: float = 0.0
    details: dict[str, Any] = Field(default_factory=dict)


class HealthReport(BaseModel):
    """Aggregated snapshot. Published payload on evt.health.report."""

    model_config = ConfigDict(extra="forbid")
    ts: float
    process: str
    hostname: str
    overall: HealthStatus
    checks: list[HealthResult]

    @classmethod
    def aggregate(cls, ctx: HealthCheckCtx, results: list[HealthResult]) -> HealthReport:
        priority = {"error": 0, "fail": 1, "warn": 2, "skipped": 3, "ok": 4}
        worst: HealthStatus = "ok"
        worst_rank = priority["ok"]
        for r in results:
            if priority[r.status] < worst_rank:
                worst = r.status
                worst_rank = priority[r.status]
        return cls(
            ts=time.time(),
            process=ctx.process,
            hostname=ctx.hostname,
            overall=worst,
            checks=results,
        )


CheckFn = Callable[[HealthCheckCtx], Awaitable[HealthResult]]


_REGISTRY: dict[str, CheckFn] = {}


def register_check(name: str) -> Callable[[CheckFn], CheckFn]:
    """Decorator: register an async health check under `name`."""

    def deco(fn: CheckFn) -> CheckFn:
        if not inspect.iscoroutinefunction(fn):
            raise TypeError(f"health check `{name}` must be async")
        if name in _REGISTRY:
            raise RuntimeError(f"duplicate health check name: {name}")
        setattr(fn, "__nat_health_name__", name)
        _REGISTRY[name] = fn
        return fn

    return deco


def list_checks() -> list[str]:
    return sorted(_REGISTRY)


async def _safe(fn: CheckFn, ctx: HealthCheckCtx) -> HealthResult:
    name = getattr(fn, "__nat_health_name__", fn.__name__)
    start = time.monotonic()
    try:
        result = await asyncio.wait_for(fn(ctx), timeout=ctx.deadline_s)
        result.elapsed_s = time.monotonic() - start
        result.name = name
        return result
    except TimeoutError:
        return HealthResult(
            name=name,
            status="fail",
            summary=f"timed out after {ctx.deadline_s}s",
            elapsed_s=ctx.deadline_s,
        )
    except Exception as exc:  # noqa: BLE001
        return HealthResult(
            name=name,
            status="error",
            summary=f"{type(exc).__name__}: {exc}",
            elapsed_s=time.monotonic() - start,
            details={"traceback": traceback.format_exc(limit=10)},
        )


async def run_all(
    ctx: HealthCheckCtx | None = None,
    include: Iterable[str] | None = None,
    exclude: Iterable[str] | None = None,
) -> HealthReport:
    """Run every registered check and aggregate."""
    importlib.import_module("harness_core.health.checks")
    ctx = ctx or HealthCheckCtx()
    include_set = set(include) if include else None
    exclude_set = set(exclude or [])
    selected = [
        (name, fn)
        for name, fn in _REGISTRY.items()
        if (include_set is None or name in include_set) and name not in exclude_set
    ]
    log = get_logger("harness_core.health")
    log.debug("running_health_checks", count=len(selected), process=ctx.process)
    results = await asyncio.gather(*(_safe(fn, ctx) for _, fn in selected))
    # Ensure name is set even if the check forgot.
    for name, result in zip([n for n, _ in selected], results):
        if not result.name:
            result.name = name
    return HealthReport.aggregate(ctx, results)


async def run_heartbeat(
    publish: Callable[[str, dict[str, Any]], Any],
    *,
    interval_s: float = 10.0,
    process: str = "harness",
    channel: str = "evt.health.report",
    stop_event: asyncio.Event | None = None,
) -> None:
    """Run all checks every `interval_s` seconds and publish to the bus."""
    stop_event = stop_event or asyncio.Event()
    log = get_logger("harness_core.health.heartbeat")
    log.info("heartbeat_started", interval_s=interval_s, channel=channel)
    while not stop_event.is_set():
        report = await run_all(HealthCheckCtx(process=process))
        try:
            result = publish(channel, report.model_dump())
            if inspect.isawaitable(result):
                await result
        except Exception as exc:  # noqa: BLE001
            log.warning("heartbeat_publish_failed", error=str(exc))
        log.debug(
            "heartbeat_tick",
            overall=report.overall,
            n_checks=len(report.checks),
        )
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
        except TimeoutError:
            continue
    log.info("heartbeat_stopped")
