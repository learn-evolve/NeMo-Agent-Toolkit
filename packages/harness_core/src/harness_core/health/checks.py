"""Builtin health checks. Importing this module registers them all.

Each check is best-effort and never raises (the runner converts
exceptions to ``status="error"`` results). External dependencies
(redis, ros2, GPU stats) are imported inside the check body so a
missing optional dep degrades to ``skipped`` instead of failing
``harness_core`` import.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from harness_core.health.registry import (
    HealthCheckCtx,
    HealthResult,
    register_check,
)

_SHIM_PORTS = {
    "llm_shim_high": int(os.environ.get("HARNESS_LLM_SHIM_HIGH_PORT", "11435")),
    "llm_shim_mid": int(os.environ.get("HARNESS_LLM_SHIM_MID_PORT", "11436")),
    "llm_shim_low": int(os.environ.get("HARNESS_LLM_SHIM_LOW_PORT", "11437")),
}


@register_check("redis")
async def check_redis(_ctx: HealthCheckCtx) -> HealthResult:
    try:
        import redis.asyncio as aredis
    except ModuleNotFoundError:
        return HealthResult(name="redis", status="skipped", summary="redis package missing")
    url = os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")
    client = aredis.from_url(url)
    try:
        pong = await client.ping()
    finally:
        try:
            await client.aclose()
        except Exception:
            pass
    return HealthResult(
        name="redis",
        status="ok" if pong else "fail",
        summary=url,
    )


async def _http_shim_check(name: str, port: int) -> HealthResult:
    try:
        import aiohttp
    except ModuleNotFoundError:
        return HealthResult(name=name, status="skipped", summary="aiohttp missing")
    url = f"http://127.0.0.1:{port}/v1/models"
    try:
        async with aiohttp.ClientSession() as s, s.get(url, timeout=aiohttp.ClientTimeout(total=2)) as resp:
            ok = resp.status < 500
            return HealthResult(
                name=name,
                status="ok" if ok else "fail",
                summary=f"HTTP {resp.status} on :{port}",
                details={"url": url},
            )
    except Exception as exc:  # noqa: BLE001
        return HealthResult(
            name=name,
            status="fail",
            summary=f"{type(exc).__name__}: {exc}",
            details={"url": url},
        )


@register_check("llm_shim_high")
async def check_llm_shim_high(_ctx: HealthCheckCtx) -> HealthResult:
    return await _http_shim_check("llm_shim_high", _SHIM_PORTS["llm_shim_high"])


@register_check("llm_shim_mid")
async def check_llm_shim_mid(_ctx: HealthCheckCtx) -> HealthResult:
    return await _http_shim_check("llm_shim_mid", _SHIM_PORTS["llm_shim_mid"])


@register_check("llm_shim_low")
async def check_llm_shim_low(_ctx: HealthCheckCtx) -> HealthResult:
    return await _http_shim_check("llm_shim_low", _SHIM_PORTS["llm_shim_low"])


@register_check("ros2_nodes")
async def check_ros2_nodes(_ctx: HealthCheckCtx) -> HealthResult:
    if not shutil.which("ros2"):
        return HealthResult(name="ros2_nodes", status="skipped", summary="ros2 not on PATH")
    import asyncio

    proc = await asyncio.create_subprocess_exec(
        "ros2", "node", "list",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
    except TimeoutError:
        proc.kill()
        return HealthResult(name="ros2_nodes", status="fail", summary="ros2 node list timed out")
    nodes = [n for n in stdout.decode().splitlines() if n.strip()]
    if not nodes:
        return HealthResult(name="ros2_nodes", status="warn", summary="no ROS2 nodes visible")
    return HealthResult(
        name="ros2_nodes",
        status="ok",
        summary=f"{len(nodes)} nodes",
        details={"nodes": nodes[:20]},
    )


@register_check("disk_free")
async def check_disk_free(_ctx: HealthCheckCtx) -> HealthResult:
    repo_root = Path(__file__).resolve().parents[5]
    runs = repo_root / "runs"
    target = runs if runs.exists() else repo_root
    usage = shutil.disk_usage(target)
    pct = usage.free / usage.total
    status = "ok" if pct > 0.05 else ("warn" if pct > 0.02 else "fail")
    return HealthResult(
        name="disk_free",
        status=status,
        summary=f"{pct * 100:.1f}% free on {target}",
        details={"free_gb": round(usage.free / 1e9, 2), "total_gb": round(usage.total / 1e9, 2)},
    )


@register_check("log_dir_write")
async def check_log_dir_write(_ctx: HealthCheckCtx) -> HealthResult:
    from harness_core.logging import get_log_dir

    target = get_log_dir()
    target.mkdir(parents=True, exist_ok=True)
    probe = target / "__healthcheck__"
    try:
        probe.write_text("ok")
        probe.unlink()
    except Exception as exc:  # noqa: BLE001
        return HealthResult(name="log_dir_write", status="fail", summary=str(exc))
    return HealthResult(name="log_dir_write", status="ok", summary=str(target))


@register_check("contracts_load")
async def check_contracts_load(_ctx: HealthCheckCtx) -> HealthResult:
    from harness_core.contracts import load_channels
    from harness_core.contracts.events import load_events
    from harness_core.contracts.interrupts import load_interrupts
    from harness_core.contracts.policy import load_policy
    from harness_core.contracts.routes import load_routes

    counts = {
        "channels": len(load_channels().channels),
        "routes": len(load_routes().routes),
        "events": len(load_events().events),
        "interrupt_levels": len(load_interrupts().levels),
        "policy_loaded": bool(load_policy()),
    }
    return HealthResult(
        name="contracts_load",
        status="ok",
        summary="all Pydantic contracts loaded",
        details=counts,
    )
