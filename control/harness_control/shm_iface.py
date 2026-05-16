"""Public re-export of the Shm Protocol. The fs-backed impl lives in agent 1's
`shm_fs.py`; this module exists so agents can `from harness_control.shm_iface import Shm`."""

from __future__ import annotations

from .contracts import Shm

__all__ = ["Shm"]
