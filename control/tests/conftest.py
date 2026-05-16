"""Test bootstrap: register Spine shims and put `control/` on sys.path.

The Spine agent owns several `harness_control.*` modules (bus_iface, channels,
testing, errors, ids, shm_iface) that may not yet exist in this worktree. We
register minimum-viable shims so the trial-runner tests can run standalone.
If the real Spine modules are present, they win — these shims only register
themselves when nothing else has registered the name.

This file is required so pytest can resolve `harness_control.*` imports
across all three trial-runner test files without duplicating ~150 lines of
shim boilerplate in each.
"""

from __future__ import annotations

import importlib
import sys
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # control/
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ensure(name: str, factory) -> types.ModuleType:
    """Register a shim module under `name` if not already importable."""
    try:
        return importlib.import_module(name)
    except Exception:
        mod = factory()
        sys.modules[name] = mod
        return mod


def _make_channels() -> types.ModuleType:
    """Channels shim with planning §5.2 constants."""
    mod = types.ModuleType("harness_control.channels")
    mod.OBS_PROPRIO, mod.OBS_IMAGE_PREFIX = "obs.proprio", "obs.image"
    mod.ACT_CMD, mod.ACT_CHUNK = "act.cmd", "act.chunk"
    mod.CTL_TRIAL_START, mod.CTL_TRIAL_GO = "ctl.trial.start", "ctl.trial.go"
    mod.CTL_TRIAL_STOP, mod.CTL_TRIAL_RESULT = "ctl.trial.stop", "ctl.trial.result"
    mod.OBS_READY, mod.EVT_LOG = "obs.ready", "evt.log"
    return mod


def _make_errors() -> types.ModuleType:
    """Errors shim providing HarnessError."""
    mod = types.ModuleType("harness_control.errors")

    class HarnessError(RuntimeError):
        """Shim HarnessError matching the Spine signature."""

    mod.HarnessError = HarnessError
    return mod


def _make_ids() -> types.ModuleType:
    """ids shim with new_trial_id()."""
    mod = types.ModuleType("harness_control.ids")
    counter = {"n": 0}

    def new_trial_id(prefix: str = "trial") -> str:
        counter["n"] += 1
        return f"{prefix}-{int(time.time() * 1000)}-{counter['n']:04d}"

    mod.new_trial_id = new_trial_id
    return mod


def _make_testing() -> types.ModuleType:
    """Testing shim providing InMemoryBus + FakeClock."""
    mod = types.ModuleType("harness_control.testing")

    class InMemoryBus:
        """Synchronous in-memory pub/sub bus for tests."""

        def __init__(self) -> None:
            self._subs: dict[str, list] = {}
            self._lock = threading.Lock()
            self.published: list[tuple[str, dict]] = []

        def publish(self, channel: str, payload: dict) -> None:
            """Record + dispatch to subscribers synchronously."""
            with self._lock:
                self.published.append((channel, payload))
                subs = list(self._subs.get(channel, ()))
            for fn in subs:
                try:
                    fn(channel, payload)
                except TypeError:
                    fn(payload)

        pub = publish
        send = publish

        def subscribe(self, channel: str, fn):
            """Append subscriber; returns an unsubscribe callable."""
            with self._lock:
                self._subs.setdefault(channel, []).append(fn)

            def unsub() -> None:
                with self._lock:
                    if fn in self._subs.get(channel, ()):
                        self._subs[channel].remove(fn)

            return unsub

    class FakeClock:
        """Deterministic clock + sleep used in rate tests."""

        def __init__(self, start: float = 0.0) -> None:
            self._t = float(start)
            self._lock = threading.Lock()

        def now(self) -> float:
            """Monotonic-style getter."""
            with self._lock:
                return self._t

        def sleep(self, dt: float) -> None:
            """Advance the clock by dt (no real sleep)."""
            with self._lock:
                self._t += max(0.0, float(dt))

        advance = sleep

    mod.InMemoryBus, mod.FakeClock = InMemoryBus, FakeClock
    return mod


def _make_shm_iface() -> types.ModuleType:
    """Shm shim: in-memory by-path KV store."""
    mod = types.ModuleType("harness_control.shm_iface")

    class Shm:
        """Tiny in-memory shm replacement."""

        def __init__(self, root: str = "/tmp/harness-shm") -> None:
            self.root = root
            self.store: dict[str, bytes] = {}

        def write(self, rel_path: str, data: bytes) -> str:
            """Store bytes; return a virtual fully-qualified path."""
            self.store[rel_path] = bytes(data)
            return f"{self.root}/{rel_path}"

        put = write
        save = write
        store_bytes = write

    mod.Shm = Shm
    return mod


def _make_bus_iface() -> types.ModuleType:
    """Bus shim that re-exports the testing InMemoryBus type."""
    mod = types.ModuleType("harness_control.bus_iface")
    mod.Bus = sys.modules["harness_control.testing"].InMemoryBus
    return mod


try:
    importlib.import_module("harness_control")
except Exception:
    pkg = types.ModuleType("harness_control")
    pkg.__path__ = [str(ROOT / "harness_control")]
    sys.modules["harness_control"] = pkg

_ensure("harness_control.errors", _make_errors)
_ensure("harness_control.channels", _make_channels)
_ensure("harness_control.ids", _make_ids)
_ensure("harness_control.testing", _make_testing)
_ensure("harness_control.shm_iface", _make_shm_iface)
_ensure("harness_control.bus_iface", _make_bus_iface)
