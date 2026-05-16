"""Unit tests for cloud-client stubs (VLA / VLM / FoundationPose)."""

from __future__ import annotations

import pytest

from harness_control.cloud_clients import PoseStub, VLAStub, VLMStub
from harness_control.schemas import ActionChunk


def test_vla_stub_returns_well_formed_action_chunk() -> None:
    """`VLAStub.infer()` returns an ActionChunk with the configured shape."""
    stub = VLAStub(n_targets=5, horizon_ms=500)
    chunk = stub.infer(rgb=None, lang="pick the sock")
    assert isinstance(chunk, ActionChunk)
    assert len(chunk.targets) == 5
    assert chunk.horizon_ms == 500
    assert chunk.source == "vla"
    # Identity action — every target's vec is all zeros, 6 dims.
    for t in chunk.targets:
        assert t.kind == "joint"
        assert t.vec == [0.0] * 6


def test_vla_stub_rejects_invalid_config() -> None:
    """`n_targets`/`horizon_ms` must be positive."""
    with pytest.raises(ValueError):
        VLAStub(n_targets=0)
    with pytest.raises(ValueError):
        VLAStub(horizon_ms=0)


def test_vla_stub_dt_offsets_are_monotonic_within_horizon() -> None:
    """dt_ms values increase across targets and stay within horizon."""
    stub = VLAStub(n_targets=4, horizon_ms=400)
    chunk = stub.infer(rgb=None, lang="x")
    offsets = [t.dt_ms for t in chunk.targets]
    assert offsets == sorted(offsets)
    assert max(offsets) <= 400


def test_vlm_stub_detect_returns_empty_list() -> None:
    """`VLMStub.detect()` always returns []."""
    assert VLMStub().detect(rgb=None) == []
    assert VLMStub().detect(rgb=b"\x00\x01\x02") == []


def test_pose_stub_returns_zero_pose_dict() -> None:
    """`PoseStub.pose()` returns a canonical zero-pose dict."""
    p = PoseStub().pose(rgbd=None)
    assert isinstance(p, dict)
    assert p["position_m"] == [0.0, 0.0, 0.0]
    assert p["rotation_rpy"] == [0.0, 0.0, 0.0]
    assert p["confidence"] == 0.0
    assert "frame" in p
