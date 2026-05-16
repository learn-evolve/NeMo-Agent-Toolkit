"""Cloud-client stubs (planning Stage I) used by Phase-1 offline runs.

These return canned, well-formed shapes so downstream code can be exercised
without VLA/VLM/FoundationPose endpoints. Real clients land in Phase 2.
"""

from harness_control.cloud_clients.pose_stub import PoseStub
from harness_control.cloud_clients.vla_stub import VLAStub
from harness_control.cloud_clients.vlm_stub import VLMStub

__all__ = ["VLAStub", "VLMStub", "PoseStub"]
