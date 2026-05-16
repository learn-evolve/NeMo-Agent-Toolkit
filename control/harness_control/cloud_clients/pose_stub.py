"""Stub FoundationPose client returning a zero 6-DoF pose (planning Stage I, §80)."""

from __future__ import annotations

from typing import Any


class PoseStub:
    """Stand-in for an `innate_pose` client. `.pose(rgbd)` returns a zero pose."""

    def __init__(self) -> None:
        """Build a no-op pose stub."""

    def pose(self, rgbd: Any) -> dict[str, Any]:
        """Return a canonical zero-pose dict (position xyz + rpy + confidence)."""
        return {
            "position_m": [0.0, 0.0, 0.0],
            "rotation_rpy": [0.0, 0.0, 0.0],
            "confidence": 0.0,
            "frame": "base_link",
        }


__all__ = ["PoseStub"]
