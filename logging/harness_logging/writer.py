"""JSONL writer with daily rotation + gzip of the previous day's file."""

from __future__ import annotations

import gzip
import json
import os
import shutil
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional


def _utcnow() -> datetime:
    """Default clock — UTC now (replaceable for tests via JsonlWriter(clock=))."""
    return datetime.now(timezone.utc)


class JsonlWriter:
    """Append-only JSONL writer; rotates daily and gzips the previous file."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        clock: Callable[[], datetime] = _utcnow,
        fsync: bool = False,
    ) -> None:
        """Bind to a base path; create parent dirs lazily."""
        self._base = Path(path)
        self._clock = clock
        self._fsync = fsync
        self._lock = threading.Lock()
        self._current_day: Optional[date] = None
        self._fh = None  # type: ignore[assignment]
        self._base.parent.mkdir(parents=True, exist_ok=True)

    # --- path helpers -------------------------------------------------------

    def _path_for(self, d: date) -> Path:
        """Return the dated path: foo.jsonl -> foo.YYYY-MM-DD.jsonl."""
        stem = self._base.stem
        suffix = self._base.suffix or ".jsonl"
        dated = f"{stem}.{d.isoformat()}{suffix}"
        return self._base.with_name(dated)

    # --- rotation -----------------------------------------------------------

    def _rotate_if_needed(self, now: datetime) -> None:
        """Close current handle and gzip yesterday's file when the day flips."""
        today = now.date()
        if self._current_day == today and self._fh is not None:
            return
        if self._fh is not None:
            try:
                self._fh.flush()
                self._fh.close()
            finally:
                self._fh = None
            if self._current_day is not None and self._current_day != today:
                self._gzip_file(self._path_for(self._current_day))
        target = self._path_for(today)
        self._fh = open(target, "a", encoding="utf-8")
        self._current_day = today

    @staticmethod
    def _gzip_file(path: Path) -> Optional[Path]:
        """Gzip ``path`` to ``path.gz`` and remove the source; return the gz path."""
        if not path.exists():
            return None
        gz = path.with_suffix(path.suffix + ".gz")
        with open(path, "rb") as src, gzip.open(gz, "wb") as dst:
            shutil.copyfileobj(src, dst)
        path.unlink()
        return gz

    # --- public API ---------------------------------------------------------

    def write(self, entry: Mapping[str, Any]) -> None:
        """Append one JSON line for ``entry``; thread-safe; honours daily rotation."""
        line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            now = self._clock()
            self._rotate_if_needed(now)
            assert self._fh is not None
            self._fh.write(line + "\n")
            self._fh.flush()
            if self._fsync:
                os.fsync(self._fh.fileno())

    def close(self) -> None:
        """Close the active file handle (no gzip — rotation handles that)."""
        with self._lock:
            if self._fh is not None:
                self._fh.flush()
                self._fh.close()
                self._fh = None

    def __enter__(self) -> "JsonlWriter":  # pragma: no cover — trivial
        return self

    def __exit__(self, *exc: object) -> None:  # pragma: no cover — trivial
        self.close()


class FakeClock:
    """Test helper — monotonic clock returning successive ``datetime`` values."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> None:
        """Move forward by ``timedelta(**kwargs)``."""
        from datetime import timedelta

        self.now = self.now + timedelta(**kwargs)
