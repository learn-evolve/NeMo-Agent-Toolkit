"""Narrator — observation-only J-3SO-voiced commentary on the bus.

Subscribes its own ``ctl.skill.narrator.*`` and emits onto
``/brain/tts`` (via the brain client). Phase 2 ports the existing
narrator skill into here.
"""
