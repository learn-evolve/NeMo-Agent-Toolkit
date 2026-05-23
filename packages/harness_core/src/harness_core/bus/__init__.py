"""Redis pub/sub primitives and retained-key helpers.

Phase 1 ports these from _legacy/pylib/harness/bus.py with thin
async wrappers so NAT workflows can await publishes.
"""
