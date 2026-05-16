"""Rosbag (.mcap) sink — async upload to B2 or fallback to local archive."""

from __future__ import annotations

import logging
import os
import shutil
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Mapping, Optional

log = logging.getLogger(__name__)


class RosbagSink:
    """Accepts .mcap paths from log entries; uploads asynchronously."""

    def __init__(
        self,
        *,
        bag_store: Optional[str | os.PathLike[str]] = None,
        b2_bucket: Optional[str] = None,
        b2_key_id: Optional[str] = None,
        b2_app_key: Optional[str] = None,
        archive_root: Optional[str | os.PathLike[str]] = None,
        max_workers: int = 2,
    ) -> None:
        """Configure either B2 creds OR a local archive directory."""
        self.bag_store = Path(bag_store) if bag_store else None
        self.b2_bucket = b2_bucket
        self.b2_key_id = b2_key_id or os.environ.get("B2_KEY_ID")
        self.b2_app_key = b2_app_key or os.environ.get("B2_APP_KEY")
        self.archive_root = Path(archive_root) if archive_root else None
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="rosbag")
        self._futures: list[Future[Optional[str]]] = []
        self._b2: Any = None
        self._b2_ready = False
        self._init_b2()

    def _init_b2(self) -> None:
        """Lazy-import b2sdk and authorize; falls back silently on failure."""
        if not (self.b2_bucket and self.b2_key_id and self.b2_app_key):
            return
        try:
            from b2sdk.v2 import B2Api, InMemoryAccountInfo  # type: ignore[import-not-found]
        except ImportError:
            log.warning("RosbagSink: b2sdk not installed; using local archive fallback.")
            return
        try:
            info = InMemoryAccountInfo()
            api = B2Api(info)
            api.authorize_account("production", self.b2_key_id, self.b2_app_key)
            self._b2 = api.get_bucket_by_name(self.b2_bucket)
            self._b2_ready = True
        except Exception as exc:  # pragma: no cover — auth failure
            log.warning("RosbagSink: B2 auth failed (%s); using local archive.", exc)

    def handle(self, entry: Mapping[str, Any]) -> None:
        """Dispatch ``data.rosbag_path`` for async upload if present."""
        data = entry.get("data") or {}
        path = data.get("rosbag_path") or data.get("bag_path")
        if not path:
            return
        bag_path = Path(path)
        if not bag_path.exists() or bag_path.suffix != ".mcap":
            log.debug("RosbagSink: skipping non-mcap or missing %s", path)
            return
        trial_id = str(entry.get("trial_id", "unknown"))
        fut = self._pool.submit(self._upload, bag_path, trial_id)
        self._futures.append(fut)

    def _upload(self, bag_path: Path, trial_id: str) -> Optional[str]:
        """B2 if ready, otherwise local archive; returns the destination URL/path."""
        try:
            if self._b2_ready and self._b2 is not None:
                file_name = f"{trial_id}/{bag_path.name}"
                uploaded = self._b2.upload_local_file(local_file=str(bag_path), file_name=file_name)
                return f"b2://{self.b2_bucket}/{file_name}@{getattr(uploaded, 'id_', '?')}"
            target_root = self.archive_root or self.bag_store
            if target_root is None:
                log.warning("RosbagSink: no destination configured for %s", bag_path)
                return None
            dest_dir = Path(target_root) / trial_id
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / bag_path.name
            shutil.copy2(bag_path, dest)
            return str(dest)
        except Exception as exc:  # pragma: no cover — defensive
            log.warning("RosbagSink: upload of %s failed (%s)", bag_path, exc)
            return None

    def stop(self, timeout: Optional[float] = 30.0) -> list[Optional[str]]:
        """Wait for in-flight uploads, then shut the pool down."""
        results: list[Optional[str]] = []
        for fut in self._futures:
            try:
                results.append(fut.result(timeout=timeout))
            except Exception as exc:  # pragma: no cover — defensive
                log.warning("RosbagSink: future failed (%s)", exc)
                results.append(None)
        self._pool.shutdown(wait=True)
        return results
