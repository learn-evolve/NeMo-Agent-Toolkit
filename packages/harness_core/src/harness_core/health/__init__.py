"""Health checks for the harness.

CRITICAL: every long-running harness process must register and run
health checks. The pattern:

  - Define a check with the ``@register_check`` decorator. It must be
    async, take a single ``HealthCheckCtx`` argument, and return a
    ``HealthResult``. Checks may not raise; failure-as-exception is
    caught and converted to a ``status="error"`` result.
  - Run all checks via ``run_all()`` for a one-shot snapshot or
    ``run_heartbeat()`` for a continuous loop that publishes
    ``evt.health.report`` on Redis.
  - The ``harness health`` CLI subcommand calls ``run_all()`` and
    prints a coloured table.

Builtin checks (registered by ``harness_core.health.checks``):

  - ``redis``          pings the bus URL
  - ``llm_shim_high``  HTTP GET on the high-tier shim port
  - ``llm_shim_mid``   ditto mid-tier
  - ``llm_shim_low``   ditto low-tier
  - ``ros2_nodes``     ``ros2 node list`` returns at least one node
  - ``disk_free``      ``runs/`` partition has >5% free
  - ``log_dir_write``  can append to ``state/logs/__healthcheck__``
  - ``contracts_load`` Pydantic loaders succeed for channels/routes/events
"""

from __future__ import annotations

# Import for the side effects of @register_check
from harness_core.health import checks as _builtin_checks  # noqa: F401
from harness_core.health.registry import (
    HealthCheckCtx,
    HealthReport,
    HealthResult,
    HealthStatus,
    list_checks,
    register_check,
    run_all,
    run_heartbeat,
)

__all__ = [
    "HealthCheckCtx",
    "HealthReport",
    "HealthResult",
    "HealthStatus",
    "list_checks",
    "register_check",
    "run_all",
    "run_heartbeat",
]
