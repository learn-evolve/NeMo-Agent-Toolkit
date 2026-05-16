"""Stub VLA client returning an identity ActionChunk (planning Stage I, §80)."""

from __future__ import annotations

from typing import Any

from harness_control.ids import new_ulid
from harness_control.schemas import ActionChunk, ChunkTarget


class VLAStub:
    """Stand-in for an `innate_vla` client: returns an identity ActionChunk."""

    def __init__(self, n_targets: int = 5, horizon_ms: int = 500) -> None:
        """Configure how many no-op steps the stub emits per chunk."""
        if n_targets <= 0:
            raise ValueError("n_targets must be > 0")
        if horizon_ms <= 0:
            raise ValueError("horizon_ms must be > 0")
        self._n = int(n_targets)
        self._horizon_ms = int(horizon_ms)

    def infer(
        self,
        rgb: Any,
        lang: str,
        *,
        trial_id: str = "stub-trial",
        plan_id: str | None = None,
        issued_at_seq: int = 0,
    ) -> ActionChunk:
        """Return an identity ActionChunk with the configured target count.

        `rgb` is accepted but unused; `lang` is folded into the chunk source-tag.
        """
        dt = max(1, self._horizon_ms // self._n)
        targets = [
            ChunkTarget(dt_ms=dt * (i + 1), kind="joint", vec=[0.0] * 6)
            for i in range(self._n)
        ]
        return ActionChunk(
            chunk_id=new_ulid(),
            trial_id=trial_id,
            plan_id=plan_id or new_ulid(),
            plan_version=1,
            issued_at_seq=int(issued_at_seq),
            horizon_ms=self._horizon_ms,
            targets=targets,
            source="vla",
        )


__all__ = ["VLAStub"]
