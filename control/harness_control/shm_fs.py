"""Filesystem-backed implementation of the harness Shm interface.

Stores image bytes under ``<shm_root>/<exp>/<trial>/<chan>/<seq:08d>.jpg``.
The bus carries the returned path; bytes never flow through Redis
(planning §5). A GC helper removes files older than N seconds for
operators that run tmpfs-backed roots.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Iterable, Sequence

from harness_control.errors import ShmError
from harness_control.shm_iface import Shm


def _safe_part(part: str) -> str:
    """Reject path-traversal-ish parts; only basename-safe segments allowed."""
    if not isinstance(part, str) or not part:
        raise ShmError("empty shm path part")
    if "/" in part or "\\" in part or part in ("..", "."):
        raise ShmError(f"unsafe shm path part: {part!r}")
    return part


class FsShm(Shm):
    """Filesystem Shm writing into ``root`` (typically tmpfs)."""

    def __init__(self, root: str | os.PathLike[str] = "/tmp/harness-shm") -> None:
        """Construct an FsShm rooted at ``root``; the directory is created lazily."""
        self._root = Path(root)

    @classmethod
    def from_settings(cls) -> "FsShm":
        """Construct an FsShm using harness_control.config.settings.shm_root."""
        from harness_control.config import settings  # local import for testability

        root = getattr(settings, "shm_root", None) or "/tmp/harness-shm"
        return cls(root=root)

    @property
    def root(self) -> Path:
        """Return the configured root directory as a Path."""
        return self._root

    # ------------------------------------------------------------------ writes
    def write_jpeg(self, parts: Sequence[str], data: bytes) -> str:
        """Write JPEG ``data`` to root/parts joined; return the absolute path."""
        if not parts:
            raise ShmError("write_jpeg requires at least one path part")
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise ShmError("write_jpeg data must be bytes")
        safe = [_safe_part(p) for p in parts]
        dest = self._root.joinpath(*safe)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as fh:
                fh.write(bytes(data))
            os.replace(tmp, dest)
        except OSError as exc:
            raise ShmError(f"write_jpeg failed at {dest}: {exc}") from exc
        return str(dest)

    def path_for(
        self, exp: str, trial: str, chan: str, seq: int, ext: str = "jpg"
    ) -> str:
        """Build a canonical SHM path (does not create the file)."""
        if seq < 0:
            raise ShmError("seq must be non-negative")
        name = f"{int(seq):08d}.{_safe_part(ext)}"
        return str(
            self._root.joinpath(_safe_part(exp), _safe_part(trial), _safe_part(chan), name)
        )

    # ------------------------------------------------------------------ reads
    def read(self, path: str | os.PathLike[str]) -> bytes:
        """Read raw bytes from ``path``; ShmError on missing or unreadable."""
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except OSError as exc:
            raise ShmError(f"read failed at {path}: {exc}") from exc

    # ------------------------------------------------------------------ gc
    def gc(self, older_than_s: float, *, now: float | None = None) -> int:
        """Delete regular files under root older than ``older_than_s`` seconds."""
        if older_than_s < 0:
            raise ShmError("older_than_s must be non-negative")
        cutoff = (time.time() if now is None else float(now)) - float(older_than_s)
        removed = 0
        if not self._root.exists():
            return 0
        for p in self._iter_files():
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
            except OSError:
                continue
        return removed

    def _iter_files(self) -> Iterable[Path]:
        """Yield every regular file under root (recursive)."""
        for dirpath, _dirnames, filenames in os.walk(self._root):
            for fn in filenames:
                yield Path(dirpath) / fn
