"""H5EpisodeWriter — round-trip the canonical innate-os layout (§8.6)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import h5py
import numpy as np
import pytest
from PIL import Image

from harness_control.episode_writer import (
    H5EpisodeWriter, DS_ACTION, DS_QPOS, DS_QVEL, DS_CAM_1, DS_CAM_2,
)


def _jpeg(h: int, w: int, c: int = 0) -> bytes:
    """Encode a constant-color HxWx3 JPEG (used as fake camera frame)."""
    arr = np.full((h, w, 3), c, dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def test_layout_matches_innate_os_exactly(tmp_path: Path) -> None:
    """T,A / T,J / T,H,W,3 datasets with correct dtypes and required attrs."""
    out = tmp_path / "episode.h5"
    w = H5EpisodeWriter(out)
    w.open(trial_id="tid-1", exp_id="exp-A", skill="wave", skill_version="abc123")
    H, W = 16, 24
    n_ticks = 5
    A, J = 10, 6
    for t in range(n_ticks):
        w.append_tick(
            action=[float(t + i) for i in range(A)],
            qpos=[0.1 * (t + i) for i in range(J)],
            qvel=[0.01 * (t + i) for i in range(J)],
            cam_1_jpeg=_jpeg(H, W, c=10),
            cam_2_jpeg=_jpeg(H, W, c=200),
        )
    conditions = {"object_pose": [0.30, -0.10, 0.05], "distractors": ["mug"]}
    w.close(outcome="success", conditions_dict=conditions)

    with h5py.File(out, "r") as f:
        assert f[DS_ACTION].shape == (n_ticks, A)
        assert f[DS_ACTION].dtype == np.float64
        assert f[DS_QPOS].shape == (n_ticks, J)
        assert f[DS_QPOS].dtype == np.float64
        assert f[DS_QVEL].shape == (n_ticks, J)
        assert f[DS_QVEL].dtype == np.float64
        assert f[DS_CAM_1].shape == (n_ticks, H, W, 3)
        assert f[DS_CAM_1].dtype == np.uint8
        assert f[DS_CAM_2].shape == (n_ticks, H, W, 3)
        assert f[DS_CAM_2].dtype == np.uint8

        # Canonical group path matches innate-os (camera_1 not cam_1).
        assert "observations" in f
        assert "observations/images" in f
        assert "observations/images/camera_1" in f
        assert "observations/images/camera_2" in f
        assert "action" in f
        assert "observations/qpos" in f
        assert "observations/qvel" in f

        # Required attrs are present and round-trip the conditions JSON.
        attrs = dict(f.attrs.items())
        assert attrs["trial_id"] == "tid-1"
        assert attrs["exp_id"] == "exp-A"
        assert attrs["skill"] == "wave"
        assert attrs["skill_version"] == "abc123"
        assert attrs["outcome"] == "success"
        round_tripped = json.loads(attrs["conditions"])
        assert round_tripped == conditions


def test_appended_values_round_trip(tmp_path: Path) -> None:
    """Action / qpos / qvel readback equals what we wrote."""
    out = tmp_path / "episode.h5"
    with H5EpisodeWriter(out) as w:
        w.open(trial_id="tid-2", exp_id="exp-B", skill="grasp", skill_version="0")
        for t in range(3):
            w.append_tick(
                action=[float(t), 1.0, 2.0],
                qpos=[float(t)] * 4,
                qvel=[float(t) * 0.1] * 4,
                cam_1_jpeg=_jpeg(8, 8, c=t * 30),
                cam_2_jpeg=_jpeg(8, 8, c=t * 30),
            )
        w.close(outcome="failure_timeout", conditions_dict={})

    with h5py.File(out, "r") as f:
        np.testing.assert_array_equal(f[DS_ACTION][0], np.array([0.0, 1.0, 2.0]))
        np.testing.assert_array_equal(f[DS_ACTION][2], np.array([2.0, 1.0, 2.0]))
        assert f[DS_QPOS][2].tolist() == [2.0, 2.0, 2.0, 2.0]
        assert f.attrs["outcome"] == "failure_timeout"
        assert json.loads(f.attrs["conditions"]) == {}


def test_image_chunking_and_compression(tmp_path: Path) -> None:
    """Images use gzip compression and per-frame chunking."""
    out = tmp_path / "ep.h5"
    w = H5EpisodeWriter(out)
    w.open("t", "e", "s", "v")
    w.append_tick(
        action=[0.0], qpos=[0.0], qvel=[0.0],
        cam_1_jpeg=_jpeg(16, 16), cam_2_jpeg=_jpeg(16, 16),
    )
    w.close(outcome="success", conditions_dict={"k": 1})
    with h5py.File(out, "r") as f:
        assert f[DS_CAM_1].compression == "gzip"
        assert f[DS_CAM_2].compression == "gzip"
        assert f[DS_CAM_1].chunks is not None
        assert f[DS_CAM_1].chunks[0] == 1  # per-frame chunking


def test_dim_drift_rejected(tmp_path: Path) -> None:
    """Changing action dim mid-episode raises the configured HarnessError."""
    from harness_control.episode_writer import HarnessError as _HE
    out = tmp_path / "bad.h5"
    w = H5EpisodeWriter(out)
    w.open("t", "e", "s", "v")
    w.append_tick(
        action=[0.0, 1.0], qpos=[0.0] * 3, qvel=[0.0] * 3,
        cam_1_jpeg=_jpeg(8, 8), cam_2_jpeg=_jpeg(8, 8),
    )
    with pytest.raises(_HE):
        w.append_tick(
            action=[0.0, 1.0, 2.0], qpos=[0.0] * 3, qvel=[0.0] * 3,
            cam_1_jpeg=_jpeg(8, 8), cam_2_jpeg=_jpeg(8, 8),
        )
    w.close(outcome="failure_exception", conditions_dict={})
