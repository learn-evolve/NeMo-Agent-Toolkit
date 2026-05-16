"""Fake robot: consumes act.cmd / act.chunk, logs to evt.log, replies via obs.

Closes the loop end-to-end on an InMemoryBus so trial_runner tests don't need
a real robot or a Redis. Each consumed action emits a synthetic
ObservationFrame.proprio on the bus.
"""

from __future__ import annotations

import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

try:
    from harness_control.channels import (
        ACT_ALL, ACT_CMD, ACT_CHUNK, EVT_LOG, OBS_PROPRIO,
    )
except Exception:  # pragma: no cover - Spine may not be present yet
    ACT_CMD = "act.cmd"
    ACT_CHUNK = "act.chunk"
    ACT_ALL = "act.*"
    EVT_LOG = "evt.log"
    OBS_PROPRIO = "obs.proprio"

try:
    from harness_control.errors import HarnessError
except Exception:  # pragma: no cover
    class HarnessError(RuntimeError):
        """Fallback HarnessError used when Spine isn't installed yet."""


def _iso_now() -> str:
    """ISO timestamp helper used by evt.log entries."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
        f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


class FakeRobotConsumer:
    """Subscribe to act.* and echo synthetic obs back onto the bus."""

    def __init__(
        self,
        bus: Any,
        trial_id: str = "trial-fake",
        n_joints: int = 6,
        clock: Optional[Callable[[], float]] = None,
        emit_obs: bool = True,
    ) -> None:
        """Bind to bus; initialize internal joint state."""
        self.bus = bus
        self.trial_id = trial_id
        self.n_joints = int(n_joints)
        self._clock = clock or time.monotonic
        self.emit_obs = emit_obs
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._qpos = [0.0] * self.n_joints
        self._qvel = [0.0] * self.n_joints
        self.cmd_count = 0
        self.chunk_count = 0
        self._seq = 0
        self._t0: Optional[float] = None
        self._unsubs: list[Any] = []
        self._psub_queue: Any = None

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        """Subscribe to act.* on the bus (sync if supported; else poll thread)."""
        self._t0 = self._clock()
        if self._try_subscribe():
            return
        if self._try_psubscribe():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="fake-robot",
        )
        self._thread.start()

    def stop(self, timeout_s: float = 2.0) -> None:
        """Tear down subscriptions / polling thread; drain pending psub messages."""
        self._stop.set()
        for u in self._unsubs:
            try:
                u()
            except Exception:
                pass
        self._unsubs.clear()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
            self._thread = None
        # Drain anything that landed in the psubscribe queue between the last
        # poll tick and stop() returning, so synchronous tests see every msg.
        q = self._psub_queue
        if q is not None:
            while q:
                self._dispatch_one(q)
            self._psub_queue = None

    # -- handlers ------------------------------------------------------------

    def on_act_cmd(self, channel: str, payload: dict[str, Any]) -> None:
        """Handle an act.cmd: step joints, log, optionally emit obs."""
        self.cmd_count += 1
        self._apply(payload)
        self._log("action.consumed", {"channel": channel, "source": payload.get("source")})
        if self.emit_obs:
            self._emit_obs()

    def on_act_chunk(self, channel: str, payload: dict[str, Any]) -> None:
        """Handle an act.chunk: same as cmd but bumps chunk_count."""
        self.chunk_count += 1
        self._apply(payload)
        self._log("chunk.consumed", {"channel": channel})
        if self.emit_obs:
            self._emit_obs()

    # -- introspection -------------------------------------------------------

    def state(self) -> dict[str, Any]:
        """Return current synthetic joint state (used by tests)."""
        return {"qpos": list(self._qpos), "qvel": list(self._qvel)}

    # -- internals -----------------------------------------------------------

    def _try_subscribe(self) -> bool:
        """Best-effort bus.subscribe wiring; falls back to polling thread."""
        sub = getattr(self.bus, "subscribe", None)
        if sub is None:
            return False
        try:
            h1 = sub(ACT_CMD, self.on_act_cmd)
            h2 = sub(ACT_CHUNK, self.on_act_chunk)
        except TypeError:
            try:
                h1 = sub(ACT_CMD, lambda p, _c=ACT_CMD: self.on_act_cmd(_c, p))
                h2 = sub(ACT_CHUNK, lambda p, _c=ACT_CHUNK: self.on_act_chunk(_c, p))
            except Exception:
                return False
        except Exception:
            return False
        if h1 is not None:
            self._unsubs.append(h1)
        if h2 is not None:
            self._unsubs.append(h2)
        return True

    def _try_psubscribe(self) -> bool:
        """psubscribe to act.* and run a thread that drains the subscriber queue."""
        psub = getattr(self.bus, "psubscribe", None)
        if psub is None:
            return False
        try:
            psub(ACT_ALL)
        except Exception:
            return False
        # InMemoryBus appends a _Subscriber to bus._subs; grab the queue ref.
        subs_list = getattr(self.bus, "_subs", None)
        if not subs_list:
            return False
        subscriber = subs_list[-1]
        queue = getattr(subscriber, "queue", None)
        if queue is None:
            return False
        self._psub_queue = queue
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._drain_queue, args=(queue,), daemon=True, name="fake-robot",
        )
        self._thread.start()
        return True

    def _drain_queue(self, queue: Any) -> None:
        """Pop (channel, payload) from `queue` and dispatch to act handlers."""
        while not self._stop.is_set():
            if not queue:
                time.sleep(0.001)
                continue
            self._dispatch_one(queue)

    def _dispatch_one(self, queue: Any) -> None:
        """Pop one entry from `queue` and route it to the correct handler."""
        try:
            channel, payload = queue.popleft()
        except IndexError:
            return
        if channel == ACT_CMD:
            self.on_act_cmd(channel, payload)
        elif channel == ACT_CHUNK:
            self.on_act_chunk(channel, payload)

    def _poll_loop(self) -> None:
        """Drain bus via .recv()/.poll() if subscribe wiring is unavailable."""
        recv = getattr(self.bus, "recv", None) or getattr(self.bus, "poll", None)
        if recv is None:
            return
        while not self._stop.is_set():
            try:
                got = recv(0.05)
            except TypeError:
                got = recv()
            if got is None:
                continue
            channel, payload = got
            if channel == ACT_CMD:
                self.on_act_cmd(channel, payload)
            elif channel == ACT_CHUNK:
                self.on_act_chunk(channel, payload)

    def _apply(self, payload: dict[str, Any]) -> None:
        """Apply a simple joint-target update to internal state."""
        vec = payload.get("vec") if isinstance(payload, dict) else None
        if isinstance(vec, (list, tuple)) and len(vec) == self.n_joints:
            new_q = [float(x) for x in vec]
            self._qvel = [n - o for n, o in zip(new_q, self._qpos)]
            self._qpos = new_q
        else:
            t = self._clock() - (self._t0 or self._clock())
            self._qpos = [0.1 * math.sin(t + j) for j in range(self.n_joints)]

    def _emit_obs(self) -> None:
        """Publish a synthetic obs.proprio so the loop has feedback."""
        t = self._clock() - (self._t0 or self._clock())
        payload = {
            "trial_id": self.trial_id,
            "t_robot": t,
            "t_wall": time.time(),
            "seq": self._seq,
            "proprio": {"qpos": list(self._qpos), "qvel": list(self._qvel), "ft": None},
        }
        self._seq += 1
        self._publish(OBS_PROPRIO, payload)

    def _publish(self, channel: str, payload: dict[str, Any]) -> None:
        """Try publish/pub/send (duck-typed bus)."""
        for name in ("publish", "pub", "send"):
            fn = getattr(self.bus, name, None)
            if fn is not None:
                fn(channel, payload)
                return

    def _log(self, event: str, data: dict[str, Any]) -> None:
        """Emit an evt.log entry; swallow if no bus available."""
        try:
            self._publish(EVT_LOG, {
                "ts": _iso_now(),
                "level": "info",
                "comp": "fake_robot",
                "trial_id": self.trial_id,
                "event": event,
                "data": data,
            })
        except Exception:
            pass


__all__ = ["FakeRobotConsumer"]
