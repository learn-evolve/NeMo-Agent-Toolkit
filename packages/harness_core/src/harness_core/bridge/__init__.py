"""Redis <-> NAT bridge.

The bridge is the only event-driven layer in the harness. It:

  1. Subscribes the channel globs in ``contracts/routes.yaml``.
  2. For each matching message, builds (or reuses) a NAT
     ``Workflow`` from the matching workflow YAML and calls
     ``Workflow.run(message)``.
  3. Mirrors the workflow's ``IntermediateStep`` stream back to Redis
     as ``evt.llm.span.*`` for external observers.
  4. Runs the ``harness_core.health`` heartbeat in the background so
     ``evt.health.report`` is always fresh.

Phase 1b lands the skeleton (router + dispatch helpers + heartbeat
hook). Phase 2 wires real workflow YAMLs and the IntermediateStep ->
Redis mirror.
"""

from __future__ import annotations

from harness_core.bridge.router import BridgeRoute, BridgeRouter, build_router_from_routes

__all__ = ["BridgeRoute", "BridgeRouter", "build_router_from_routes"]
