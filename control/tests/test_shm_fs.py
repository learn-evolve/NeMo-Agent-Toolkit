"""Unit tests for ``harness_control.shm_fs.FsShm``."""

from __future__ import annotations

import os
import time

import pytest

from harness_control.errors import ShmError
from harness_control.shm_fs import FsShm


JPEG_MAGIC = b"\xff\xd8\xff\xe0" + b"\x00" * 12  # JPEG SOI + APP0 stub


def test_write_jpeg_roundtrip(tmp_path) -> None:
    """write_jpeg + read returns identical bytes via the path it returned."""
    shm = FsShm(root=tmp_path)
    path = shm.write_jpeg(["expA", "trial-0001", "cam_1", "00000007.jpg"], JPEG_MAGIC)
    assert os.path.isfile(path)
    assert path.startswith(str(tmp_path))
    assert shm.read(path) == JPEG_MAGIC


def test_path_for_canonical_naming(tmp_path) -> None:
    """path_for builds the canonical 8-digit-seq path layout."""
    shm = FsShm(root=tmp_path)
    p = shm.path_for("expA", "trial-0001", "cam_2", 42)
    expected = str(tmp_path / "expA" / "trial-0001" / "cam_2" / "00000042.jpg")
    assert p == expected


def test_unsafe_parts_rejected(tmp_path) -> None:
    """Path-traversal parts (../) or with separators raise ShmError."""
    shm = FsShm(root=tmp_path)
    for bad in [["..", "x.jpg"], ["a/b", "x.jpg"], ["", "x.jpg"]]:
        with pytest.raises(ShmError):
            shm.write_jpeg(bad, b"\xff\xd8")


def test_read_missing_raises(tmp_path) -> None:
    """Reading a non-existent path raises ShmError."""
    shm = FsShm(root=tmp_path)
    with pytest.raises(ShmError):
        shm.read(tmp_path / "missing.jpg")


def test_gc_removes_only_old_files(tmp_path) -> None:
    """GC deletes files older than the cutoff, leaves fresh ones alone."""
    shm = FsShm(root=tmp_path)
    new_path = shm.write_jpeg(["e", "t", "c", "00000001.jpg"], JPEG_MAGIC)
    old_path = shm.write_jpeg(["e", "t", "c", "00000002.jpg"], JPEG_MAGIC)
    # Backdate old_path 100 seconds.
    old_ts = time.time() - 100
    os.utime(old_path, (old_ts, old_ts))
    removed = shm.gc(older_than_s=60)
    assert removed == 1
    assert os.path.isfile(new_path)
    assert not os.path.exists(old_path)


def test_gc_on_empty_root_is_zero(tmp_path) -> None:
    """GC on a non-existent root simply returns 0."""
    shm = FsShm(root=tmp_path / "does-not-yet-exist")
    assert shm.gc(older_than_s=1) == 0


def test_gc_negative_raises(tmp_path) -> None:
    """Negative ``older_than_s`` is rejected with ShmError."""
    shm = FsShm(root=tmp_path)
    with pytest.raises(ShmError):
        shm.gc(older_than_s=-1)
