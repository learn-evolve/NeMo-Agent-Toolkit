"""Canned-obs sensor publisher for stub / test mode (planning §5.2).

Publishes:
- obs.proprio  @ 50 Hz   — payload is the ObservationFrame.proprio dict
- obs.image.cam_1 @ 10 Hz — Redis carries a path to a JPEG written via shm
- obs.image.cam_2 @ 10 Hz — same

Image bytes go via the shm by-path convention (planning §5.2); proprio is a
small JSON payload published directly through the bus.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Optional

import numpy as np

try:
    from harness_control.channels import (
        OBS_PROPRIO, OBS_IMAGE_PREFIX, OBS_READY,
    )
except Exception:  # pragma: no cover - Spine may not be present yet
    OBS_PROPRIO = "obs.proprio"
    OBS_IMAGE_PREFIX = "obs.image"
    OBS_READY = "obs.ready"

try:
    from harness_control.errors import HarnessError
except Exception:  # pragma: no cover
    class HarnessError(RuntimeError):
        """Fallback HarnessError used when Spine isn't installed yet."""


def _make_canned_jpeg(h: int, w: int) -> bytes:
    """Build a tiny constant-grey JPEG once (reused across ticks)."""
    from io import BytesIO
    from PIL import Image  # local import keeps Pillow optional at import time

    arr = np.full((h, w, 3), 128, dtype=np.uint8)
    buf = BytesIO()
    Image.fromarray(arr).save(buf, format="JPEG", quality=70)
    return buf.getvalue()


ClockFn = Callable[[], float]
SleepFn = Callable[[float], None]


class FakeSensorPublisher:
    """Publish sinusoidal proprio + still-frame images at fixed rates.

    Bus / shm are duck-typed; an InMemoryBus + an in-memory Shm both work.
    """

    def __init__(
        self,
        bus: Any,
        shm: Any,
        trial_id: str = "trial-fake",
        n_joints: int = 6,
        proprio_hz: float = 50.0,
        image_hz: float = 10.0,
        image_hw: tuple[int, int] = (32, 32),
        cameras: tuple[str, ...] = ("cam_1", "cam_2"),
        clock: Optional[ClockFn] = None,
        sleep: Optional[SleepFn] = None,
    ) -> None:
        """Wire up the bus, shm, trial_id, rates, and clock injection."""
        self.bus = bus
        self.shm = shm
        self.trial_id = trial_id
        self.n_joints = int(n_joints)
        self.proprio_hz = float(proprio_hz)
        self.image_hz = float(image_hz)
        self.image_hw = image_hw
        self.cameras = tuple(cameras)
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._jpeg = _make_canned_jpeg(image_hw[0], image_hw[1])
        self.proprio_count = 0
        self.image_counts: dict[str, int] = {c: 0 for c in cameras}

    # -- lifecycle -----------------------------------------------------------

    def start(self, run_for_s: Optional[float] = None) -> None:
        """Start the publisher thread; optionally auto-stop after `run_for_s`."""
        if self._thread is not None and self._thread.is_alive():
            raise HarnessError("FakeSensorPublisher already running")
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(run_for_s,), daemon=True, name="fake-sensors",
        )
        self._thread.start()

    def stop(self, timeout_s: float = 2.0) -> None:
        """Signal stop and join the publisher thread."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
            self._thread = None

    # -- one-shot helpers (also drive deterministic tests) -------------------

    def publish_obs_ready(self) -> None:
        """Emit the obs.ready event marking the bridge as resetted."""
        self._publish(OBS_READY, {"trial_id": self.trial_id, "t_robot_ready": 0.0})

    def tick_proprio(self, t_robot: float, seq: int) -> dict[str, Any]:
        """Build + publish one proprio frame; returns the payload for testing."""
        qpos = [0.5 * math.sin(t_robot + j) for j in range(self.n_joints)]
        qvel = [0.5 * math.cos(t_robot + j) for j in range(self.n_joints)]
        payload = {
            "trial_id": self.trial_id,
            "t_robot": t_robot,
            "t_wall": time.time(),
            "seq": seq,
            "proprio": {"qpos": qpos, "qvel": qvel, "ft": None},
        }
        self._publish(OBS_PROPRIO, payload)
        self.proprio_count += 1
        return payload

    def tick_image(self, cam: str, t_robot: float, seq: int) -> dict[str, Any]:
        """Write a canned JPEG to shm and publish the path on obs.image.<cam>."""
        path = self._write_shm(cam, seq, self._jpeg)
        payload = {
            "trial_id": self.trial_id,
            "t_robot": t_robot,
            "t_wall": time.time(),
            "seq": seq,
            "cam": cam,
            "path": str(path),
            "bytes": len(self._jpeg),
        }
        self._publish(f"{OBS_IMAGE_PREFIX}.{cam}", payload)
        self.image_counts[cam] = self.image_counts.get(cam, 0) + 1
        return payload

    # -- internals -----------------------------------------------------------

    def _run(self, run_for_s: Optional[float]) -> None:
        """Schedule ticks against the injected clock; honors stop event."""
        proprio_dt = 1.0 / self.proprio_hz
        image_dt = 1.0 / self.image_hz
        t0 = self._clock()
        next_proprio = t0
        next_image = t0
        proprio_seq = 0
        image_seq = {c: 0 for c in self.cameras}
        while not self._stop.is_set():
            now = self._clock()
            if run_for_s is not None and (now - t0) >= run_for_s:
                return
            t_robot = now - t0
            if now >= next_proprio:
                self.tick_proprio(t_robot, proprio_seq)
                proprio_seq += 1
                next_proprio += proprio_dt
            if now >= next_image:
                for cam in self.cameras:
                    self.tick_image(cam, t_robot, image_seq[cam])
                    image_seq[cam] += 1
                next_image += image_dt
            wait = min(next_proprio, next_image) - self._clock()
            if wait > 0:
                self._sleep(wait)

    def _publish(self, channel: str, payload: dict[str, Any]) -> None:
        """Try `publish` then `pub` then `send` on the bus (duck-typed)."""
        for name in ("publish", "pub", "send"):
            fn = getattr(self.bus, name, None)
            if fn is not None:
                fn(channel, payload)
                return
        raise HarnessError(f"bus {type(self.bus).__name__} has no publish/pub/send")

    def _write_shm(self, cam: str, seq: int, data: bytes) -> Any:
        """Best-effort shm writer; supports several common API shapes."""
        for name in ("write", "put", "store", "save"):
            fn = getattr(self.shm, name, None)
            if fn is not None:
                rel = f"{self.trial_id}/{cam}/{seq:07d}.jpg"
                try:
                    return fn(rel, data)
                except TypeError:
                    # some implementations want (cam, seq, data)
                    return fn(cam, seq, data)
        raise HarnessError(f"shm {type(self.shm).__name__} has no write/put/store/save")


__all__ = ["FakeSensorPublisher"]
