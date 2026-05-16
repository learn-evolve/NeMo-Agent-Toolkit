"""Canonical HDF5 episode writer matching the innate-os layout (planning §8.6).

Layout (must match `innate-os/skills/<name>/episode_0.h5`):

    /action                              (T, A)        float64
    /observations/qpos                   (T, J)        float64
    /observations/qvel                   (T, J)        float64
    /observations/images/camera_1        (T, H, W, 3)  uint8
    /observations/images/camera_2        (T, H, W, 3)  uint8

Root attrs we additionally write (backwards-compatible — innate-os ignores
unknown attrs):

    trial_id, exp_id, skill, skill_version, outcome, conditions (JSON string)
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Any, Optional, Union

import h5py
import numpy as np
from PIL import Image

try:
    from harness_control.errors import HarnessError
except Exception:  # pragma: no cover - Spine may not be present at import time
    class HarnessError(RuntimeError):
        """Fallback HarnessError used when Spine isn't installed yet."""


# Canonical dataset paths (planning §8.6 — match innate-os/skills/wave/episode_0.h5).
# NOTE: HDF5 keys use `camera_1` (innate-os format) while bus channels use
# `cam_1` (§5.2). Both are intentional; do NOT "fix" this drift.
DS_ACTION = "action"
DS_QPOS = "observations/qpos"
DS_QVEL = "observations/qvel"
DS_CAM_1 = "observations/images/camera_1"
DS_CAM_2 = "observations/images/camera_2"


def _decode_image(buf: Union[bytes, bytearray, memoryview, np.ndarray]) -> np.ndarray:
    """Decode JPEG/PNG bytes (or pass-through array) into uint8 HxWx3."""
    if isinstance(buf, np.ndarray):
        arr = buf
    else:
        arr = np.asarray(Image.open(io.BytesIO(bytes(buf))).convert("RGB"))
    if arr.dtype != np.uint8:
        arr = arr.astype(np.uint8)
    if arr.ndim != 3 or arr.shape[-1] != 3:
        raise HarnessError(f"image must be HxWx3 uint8, got shape={arr.shape} dtype={arr.dtype}")
    return arr


class H5EpisodeWriter:
    """Streaming writer for a single trial's canonical episode.h5."""

    def __init__(self, path: Union[str, os.PathLike[str]]) -> None:
        """Hold the target path; the file is created on `open(...)`."""
        self.path = Path(path)
        self._h5: Optional[h5py.File] = None
        self._t: int = 0
        self._A: Optional[int] = None
        self._J: Optional[int] = None
        self._H: Optional[int] = None
        self._W: Optional[int] = None
        self._meta: dict[str, Any] = {}

    # -- lifecycle -----------------------------------------------------------

    def open(self, trial_id: str, exp_id: str, skill: str, skill_version: str) -> None:
        """Create the .h5 and stash identifying attrs (written at close)."""
        if self._h5 is not None:
            raise HarnessError("episode writer already open")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._h5 = h5py.File(self.path, "w")
        self._meta = {
            "trial_id": trial_id,
            "exp_id": exp_id,
            "skill": skill,
            "skill_version": skill_version,
        }
        self._t = 0

    def append_tick(
        self,
        action: Union[list[float], np.ndarray],
        qpos: Union[list[float], np.ndarray],
        qvel: Union[list[float], np.ndarray],
        cam_1_jpeg: Union[bytes, bytearray, memoryview, np.ndarray],
        cam_2_jpeg: Union[bytes, bytearray, memoryview, np.ndarray],
    ) -> None:
        """Append one timestep. JPEG bytes are decoded; arrays pass through."""
        if self._h5 is None:
            raise HarnessError("episode writer not open")
        a = np.asarray(action, dtype=np.float64)
        q = np.asarray(qpos, dtype=np.float64)
        v = np.asarray(qvel, dtype=np.float64)
        i1 = _decode_image(cam_1_jpeg)
        i2 = _decode_image(cam_2_jpeg)

        if self._t == 0:
            self._A = int(a.shape[0])
            self._J = int(q.shape[0])
            if v.shape[0] != self._J:
                raise HarnessError(f"qvel dim {v.shape[0]} != qpos dim {self._J}")
            self._H, self._W = int(i1.shape[0]), int(i1.shape[1])
            if i2.shape[:2] != (self._H, self._W):
                raise HarnessError(f"cam_2 shape {i2.shape[:2]} != cam_1 {self._H, self._W}")
            self._create_datasets()
        else:
            if a.shape[0] != self._A:
                raise HarnessError(f"action dim drift: {a.shape[0]} vs {self._A}")
            if q.shape[0] != self._J or v.shape[0] != self._J:
                raise HarnessError(f"qpos/qvel dim drift at t={self._t}")
            if i1.shape != (self._H, self._W, 3) or i2.shape != (self._H, self._W, 3):
                raise HarnessError(f"image shape drift at t={self._t}")

        t = self._t
        self._resize_to(t + 1)
        self._h5[DS_ACTION][t] = a
        self._h5[DS_QPOS][t] = q
        self._h5[DS_QVEL][t] = v
        self._h5[DS_CAM_1][t] = i1
        self._h5[DS_CAM_2][t] = i2
        self._t = t + 1

    def close(self, outcome: str, conditions_dict: Optional[dict[str, Any]] = None) -> Path:
        """Finalize attrs and close the file. Returns the written path."""
        if self._h5 is None:
            raise HarnessError("episode writer not open")
        attrs = self._h5.attrs
        attrs["trial_id"] = self._meta.get("trial_id", "")
        attrs["exp_id"] = self._meta.get("exp_id", "")
        attrs["skill"] = self._meta.get("skill", "")
        attrs["skill_version"] = self._meta.get("skill_version", "")
        attrs["outcome"] = outcome
        attrs["conditions"] = json.dumps(conditions_dict or {}, sort_keys=True, default=str)
        self._h5.flush()
        self._h5.close()
        self._h5 = None
        return self.path

    # -- context manager -----------------------------------------------------

    def __enter__(self) -> "H5EpisodeWriter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._h5 is not None:
            try:
                self._h5.close()
            finally:
                self._h5 = None

    # -- internals -----------------------------------------------------------

    def _create_datasets(self) -> None:
        """Create resizable, chunked datasets sized from the first tick."""
        assert self._h5 is not None
        f = self._h5
        A, J, H, W = self._A, self._J, self._H, self._W
        f.create_dataset(
            DS_ACTION, shape=(0, A), maxshape=(None, A),
            dtype="float64", chunks=(64, A),
        )
        f.create_dataset(
            DS_QPOS, shape=(0, J), maxshape=(None, J),
            dtype="float64", chunks=(64, J),
        )
        f.create_dataset(
            DS_QVEL, shape=(0, J), maxshape=(None, J),
            dtype="float64", chunks=(64, J),
        )
        f.create_dataset(
            DS_CAM_1, shape=(0, H, W, 3), maxshape=(None, H, W, 3),
            dtype="uint8", chunks=(1, H, W, 3), compression="gzip", compression_opts=4,
        )
        f.create_dataset(
            DS_CAM_2, shape=(0, H, W, 3), maxshape=(None, H, W, 3),
            dtype="uint8", chunks=(1, H, W, 3), compression="gzip", compression_opts=4,
        )

    def _resize_to(self, t: int) -> None:
        """Resize all datasets to the new length t."""
        assert self._h5 is not None
        f = self._h5
        f[DS_ACTION].resize((t, self._A))
        f[DS_QPOS].resize((t, self._J))
        f[DS_QVEL].resize((t, self._J))
        f[DS_CAM_1].resize((t, self._H, self._W, 3))
        f[DS_CAM_2].resize((t, self._H, self._W, 3))


__all__ = ["H5EpisodeWriter"]
