"""Hugging Face sink — builds per-exp staging dir + uploads metadata.parquet (§39)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Mapping, Optional

log = logging.getLogger(__name__)


class HfSink:
    """Gated by ``settings.hf_push``; no-op without huggingface_hub or push flag."""

    def __init__(
        self,
        *,
        exp_id: str,
        skill_name: str,
        staging_root: str | os.PathLike[str],
        namespace: str = "innate-inc",
        push: bool = False,
        visibility: str = "private",
        token: Optional[str] = None,
    ) -> None:
        """Initialise; ``push=False`` writes parquet locally but never uploads."""
        self.exp_id = exp_id
        self.skill_name = skill_name
        self.namespace = namespace
        self.push = push
        self.visibility = visibility
        self.token = token or os.environ.get("HF_TOKEN")
        self.staging = Path(staging_root) / exp_id / "hf_staging"
        self.staging.mkdir(parents=True, exist_ok=True)
        self._hub: Any = None
        self._enabled = False

    def start(self) -> bool:
        """Lazy-import huggingface_hub; sink stays passive if missing."""
        if not self.push:
            log.info("HfSink: push disabled; staging-only mode.")
            return False
        try:
            from huggingface_hub import HfApi, upload_folder  # type: ignore[import-not-found]
        except ImportError:
            log.warning("HfSink: huggingface_hub not installed; sink disabled (no-op).")
            return False
        self._hub = {"HfApi": HfApi, "upload_folder": upload_folder}
        self._enabled = True
        return True

    @property
    def repo_id(self) -> str:
        """Episodes repo id per §39.1."""
        return f"{self.namespace}/skill-{self.skill_name}-episodes"

    def handle(self, entry: Mapping[str, Any]) -> None:
        """Accumulate event data into a local jsonl scratch file in staging."""
        # The actual parquet is built by parquet_builder at exp-end; here we
        # capture row-level events for downstream assembly.
        scratch = self.staging / "events.jsonl"
        with open(scratch, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(entry), separators=(",", ":")) + "\n")

    def push_folder(self, folder: Optional[str | os.PathLike[str]] = None) -> Optional[str]:
        """Upload ``folder`` (default: staging) — returns the commit url or None."""
        folder = Path(folder) if folder else self.staging
        if not self._enabled:
            log.info("HfSink: sink not enabled; skipping push of %s.", folder)
            return None
        upload_folder = self._hub["upload_folder"]
        try:
            res = upload_folder(
                folder_path=str(folder),
                repo_id=self.repo_id,
                repo_type="dataset",
                commit_message=f"exp-{self.exp_id}",
                token=self.token,
            )
            return getattr(res, "commit_url", None) or str(res)
        except Exception as exc:  # pragma: no cover — network/auth failure
            log.warning("HfSink: upload_folder failed (%s)", exc)
            return None

    def stop(self) -> None:
        """No persistent connection; nothing to release."""
        self._enabled = False
