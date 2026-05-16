"""Weights & Biases sink — lazy import; no-op without credentials."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Mapping, Optional

log = logging.getLogger(__name__)


class WandbSink:
    """One W&B run per ``exp_id``; per-trial metrics logged."""

    def __init__(
        self,
        *,
        exp_id: str,
        project: str = "innate-evolution",
        run_name: Optional[str] = None,
        api_key: Optional[str] = None,
        key_path: Optional[str | os.PathLike[str]] = None,
    ) -> None:
        """Initialise; sink becomes a no-op if wandb/key are missing."""
        self.exp_id = exp_id
        self.project = project
        self.run_name = run_name or exp_id
        self._run: Any = None
        self._enabled = False
        self._wandb: Any = None
        self._api_key = api_key or self._read_key(key_path)

    @staticmethod
    def _read_key(key_path: Optional[str | os.PathLike[str]]) -> Optional[str]:
        """Read ``wandb.txt`` if it exists (per §10.1)."""
        if not key_path:
            return os.environ.get("WANDB_API_KEY")
        p = Path(key_path)
        if p.is_file():
            return p.read_text(encoding="utf-8").strip() or None
        return None

    def start(self) -> bool:
        """Init the W&B run; returns ``True`` if active, ``False`` if no-op."""
        if not self._api_key:
            log.info("WandbSink: no API key; sink disabled (no-op).")
            return False
        try:
            import wandb  # type: ignore[import-not-found]
        except ImportError:
            log.warning("WandbSink: wandb not installed; sink disabled (no-op).")
            return False
        os.environ.setdefault("WANDB_API_KEY", self._api_key)
        self._wandb = wandb
        try:
            self._run = wandb.init(project=self.project, name=self.run_name, id=self.exp_id, resume="allow")
        except Exception as exc:  # pragma: no cover — network failure path
            log.warning("WandbSink: wandb.init failed (%s); sink disabled.", exc)
            return False
        self._enabled = True
        return True

    def handle(self, entry: Mapping[str, Any]) -> None:
        """Log per-trial metrics; ignored if sink is disabled."""
        if not self._enabled or self._run is None:
            return
        event = entry.get("event", "")
        data = entry.get("data") or {}
        # Per-trial outcome — log as a single scalar set.
        if event in {"trial.success", "trial.stop"}:
            payload = {
                "trial_id": entry.get("trial_id"),
                "outcome": data.get("outcome"),
                "duration_s": data.get("duration_s"),
                "replan_count": data.get("replan_count"),
            }
            try:
                self._wandb.log({k: v for k, v in payload.items() if v is not None})
            except Exception as exc:  # pragma: no cover — defensive
                log.warning("WandbSink: log failed (%s)", exc)

    def stop(self) -> None:
        """Finalise the W&B run, if any."""
        if self._enabled and self._run is not None:
            try:
                self._run.finish()
            except Exception:  # pragma: no cover — defensive
                pass
        self._enabled = False
        self._run = None
