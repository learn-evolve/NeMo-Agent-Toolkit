"""Compatibility helpers for legacy runtime skills.

The NAT rewrite moved typed contracts into ``harness_core``. Runtime
skills in ``/home/jetson1/skills`` still import ``harness.narration`` and
``harness.validators`` directly, so this package keeps that old import
surface alive while those skills are migrated.
"""

from __future__ import annotations

from . import bt_compile, inventory, lessons, skill_eval, validators

__all__ = ["bt_compile", "inventory", "lessons", "narration", "skill_eval", "validators"]
