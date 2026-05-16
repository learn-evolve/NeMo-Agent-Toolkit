"""harness-logging — JSONL tee + cloud sinks for the learning harness."""

from __future__ import annotations

# LogError is the package's HarnessError subclass — defined here to avoid
# a circular import on harness_control which Spine is still writing.
try:
    from harness_control.errors import HarnessError as _HarnessError
except Exception:  # pragma: no cover — Spine import not yet integrated
    class _HarnessError(Exception):
        """Stand-in for harness_control.errors.HarnessError during isolated dev."""


class LogError(_HarnessError):
    """Raised on logging subsystem failures (schema, IO, sink)."""


from .writer import JsonlWriter  # noqa: E402
from .tee import LoggingTee  # noqa: E402
from .wandb_sink import WandbSink  # noqa: E402
from .hf_sink import HfSink  # noqa: E402
from .rosbag_sink import RosbagSink  # noqa: E402
from .parquet_builder import build_episodes_parquet  # noqa: E402
from .sft_builder import build_sft_parquet  # noqa: E402

__all__ = [
    "LogError",
    "JsonlWriter",
    "LoggingTee",
    "WandbSink",
    "HfSink",
    "RosbagSink",
    "build_episodes_parquet",
    "build_sft_parquet",
]
