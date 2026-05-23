"""BT state observer.

Derives a synthetic ``evt.bt.tick`` / ``evt.bt.leaf.transition`` stream
from the existing ``evt.attempt.*`` events on the bus, so workflows can
react to BT state without waiting for an additive emit inside
``/home/jetson1/skills/behavior-tree-runner/``.

This is a package boundary so importers can rely on
``from harness_core import bt_observer`` while the observer is wired.
"""
