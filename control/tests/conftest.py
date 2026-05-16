"""Test bootstrap: stub the Spine-owned modules so our tier imports cleanly.

The parallel Spine agent owns `harness_control.{bus_iface, shm_iface,
errors, config, schemas, channels}`. While those files may not yet
exist in this worktree, the implementation modules under test import
from them. Here we install minimal, in-memory stand-ins under those
import paths *before* any test module is loaded.

If the real Spine modules do exist by integration time, this shim is a
no-op for them — we only fill in what's missing.
"""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path


def _ensure_pkg(name: str, search_path: list[str] | None = None) -> types.ModuleType:
    """Ensure a parent package module exists in sys.modules; return it."""
    if name in sys.modules:
        mod = sys.modules[name]
        if search_path and not getattr(mod, "__path__", None):
            mod.__path__ = search_path  # type: ignore[attr-defined]
        return mod
    mod = types.ModuleType(name)
    mod.__path__ = search_path or []  # mark as a package so submodules can attach
    sys.modules[name] = mod
    return mod


def _install_stub(name: str, builder) -> None:
    """Install ``builder()`` as ``sys.modules[name]`` if no real module exists."""
    if name in sys.modules:
        return
    try:
        __import__(name)
        return  # real module took it
    except Exception:
        pass
    sys.modules[name] = builder()


# Make `control/` importable so `import harness_control...` resolves.
HERE = Path(__file__).resolve().parent
CONTROL = HERE.parent
if str(CONTROL) not in sys.path:
    sys.path.insert(0, str(CONTROL))

HC_DIR = CONTROL / "harness_control"
HC_SWARM_DIR = HC_DIR / "swarm"
_ensure_pkg("harness_control", [str(HC_DIR)])
_ensure_pkg("harness_control.swarm", [str(HC_SWARM_DIR)])


def _build_errors() -> types.ModuleType:
    m = types.ModuleType("harness_control.errors")

    class HarnessError(Exception):
        """Base error type for the harness control plane."""

    class BusError(HarnessError):
        """Raised when the underlying bus transport fails."""

    class ShmError(HarnessError):
        """Raised when the shared-memory store fails."""

    m.HarnessError = HarnessError
    m.BusError = BusError
    m.ShmError = ShmError
    return m


def _build_bus_iface() -> types.ModuleType:
    m = types.ModuleType("harness_control.bus_iface")

    class Bus:
        """Minimal abstract Bus contract used by the stubbed tests."""

        def publish(self, channel, payload):  # pragma: no cover - abstract
            raise NotImplementedError

        def psubscribe(self, pattern):  # pragma: no cover - abstract
            raise NotImplementedError

    m.Bus = Bus
    return m


def _build_shm_iface() -> types.ModuleType:
    m = types.ModuleType("harness_control.shm_iface")

    class Shm:
        """Minimal abstract Shm contract used by the stubbed tests."""

        def write_jpeg(self, parts, data):  # pragma: no cover - abstract
            raise NotImplementedError

    m.Shm = Shm
    return m


def _build_config() -> types.ModuleType:
    m = types.ModuleType("harness_control.config")

    class _Settings:
        redis_url = os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")
        shm_root = os.environ.get("HARNESS_SHM_ROOT", "/tmp/harness-shm")
        bot_id = os.environ.get("HARNESS_BOT_ID", "test-bot")
        mqtt_host = "127.0.0.1"
        mqtt_port = 1883
        mqtt_username = None
        mqtt_password = None

    m.settings = _Settings()
    return m


_install_stub("harness_control.errors", _build_errors)
_install_stub("harness_control.bus_iface", _build_bus_iface)
_install_stub("harness_control.shm_iface", _build_shm_iface)
_install_stub("harness_control.config", _build_config)
