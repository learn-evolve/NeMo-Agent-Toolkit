# Logs and health checks

The two pieces of harness infrastructure that **every process must
participate in**. Both live under `packages/harness_core/` and are
import-once-configured-everywhere.

## Logs — `harness_core.logging`

`structlog` + Python's stdlib `logging`, configured once per process
via `configure_logging(process="<name>")`. The result:

| Sink | When | What |
|------|------|------|
| Rotating file at `state/logs/<process>.log` | always | JSON lines, one per event, ready to ingest into `log-stream` |
| Pretty console renderer | when stderr is a TTY | human-readable level + key=value fields |
| `evt.log` mirror (opt-in) | when `bus=...` is passed | Pydantic `LogEntry` envelope on Redis |

Use it like this:

```python
from harness_core.logging import configure_logging, get_logger, bind_context

configure_logging(process="bridge")
log = get_logger(__name__)

with bind_context(trial_id="t-001", agent_name="planner"):
    log.info("dispatching", channel="ctl.agent.planner.invoke")
```

Three `ContextVar`s are auto-merged into every event:

- `trial_id` — set by the bridge when `ctl.trial.start` arrives.
- `agent_name` — set by each workflow function on entry.
- `span_id` — set by the bus client on every publish so producers and
  consumers can join their lines.

**Rule.** Every long-running process calls `configure_logging()` once
at startup. No `print()`, no `logging.basicConfig()`, no per-module
`logger = ...` boilerplate — just `get_logger(__name__)`.

## Health checks — `harness_core.health`

A decorator-driven async registry. Built-in checks:

| Check | What it verifies |
|-------|------------------|
| `redis` | `PING` on `HARNESS_REDIS_URL` (default `redis://127.0.0.1:6379/0`) |
| `llm_shim_high` / `llm_shim_mid` / `llm_shim_low` | HTTP `GET /v1/models` on each shim port (11435 / 11436 / 11437) |
| `ros2_nodes` | `ros2 node list` returns at least one node |
| `disk_free` | the partition holding `runs/` has >5% free |
| `log_dir_write` | `state/logs/` is writable |
| `contracts_load` | every Pydantic contract loader succeeds (channels, routes, events, interrupts, policy) |

Add your own with the decorator:

```python
from harness_core.health import register_check, HealthCheckCtx, HealthResult

@register_check("my_check")
async def _my_check(_ctx: HealthCheckCtx) -> HealthResult:
    ...
    return HealthResult(name="my_check", status="ok", summary="...")
```

### `harness health` CLI

```
$ harness health
  OK      redis              redis://127.0.0.1:6379/0 (12 ms)
  OK      contracts_load     all Pydantic contracts loaded (1409 ms)
  WARN    disk_free          11.7% free on /home/jetson1/.learning-harness/runs (2 ms)
  ...
  overall: WARN
```

Exit codes: `0` ok, `1` degraded (warn/skipped), `2` down
(fail/error). Wire this into `systemd`, CI, and any container
healthcheck.

### Heartbeat on the bus

`run_heartbeat(publish, interval_s=10, channel="evt.health.report")`
runs every check on a loop and publishes the aggregated `HealthReport`
to Redis. The bridge spawns one in its asyncio loop on startup so
external observers always have a fresh view.
