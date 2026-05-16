"""Stub VLM client: returns an empty detections list (planning Stage I, §80)."""

from __future__ import annotations

from typing import Any


class VLMStub:
    """Stand-in for an `innate_vlm` client. `.detect(rgb)` returns []."""

    def __init__(self) -> None:
        """Build a no-op VLM stub."""

    def detect(self, rgb: Any) -> list[dict[str, Any]]:
        """Return an empty detections list regardless of input."""
        return []


__all__ = ["VLMStub"]
