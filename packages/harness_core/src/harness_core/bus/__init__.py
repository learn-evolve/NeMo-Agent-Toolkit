"""Redis pub/sub primitives.

The transport is intentionally simple: synchronous publish + a
subscriber-loop helper that handles the SIGINT-clean teardown pattern
the legacy `pylib/harness/bus_log.py` established (now in git history).

The `Bus.invoke_envelope` helper builds the standard
`{channel, payload, trace_id?}` shape consumed by every bridge target
and re-published on `ctl.agent.<name>.invoke` / `.buffer`.

Async wrappers belong at the NAT bridge boundary.
"""

from harness_core.bus.client import Bus, InvokeEnvelope, default_redis_url

__all__ = ["Bus", "InvokeEnvelope", "default_redis_url"]
