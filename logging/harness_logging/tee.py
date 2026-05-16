"""LoggingTee — subscribes to the bus and fans out to JSONL + cloud sinks."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Protocol

from .writer import JsonlWriter

log = logging.getLogger(__name__)


class _Sink(Protocol):
    def handle(self, entry: Mapping[str, Any]) -> None: ...
    def stop(self) -> Any: ...


# These imports are deferred and tolerant of Spine not being available yet.
def _spine_imports() -> tuple[Any, Any]:
    """Return ``(Bus, EVT_ALL)`` or ``(None, "evt.*")`` if Spine is absent."""
    try:
        from harness_control.bus_iface import Bus  # type: ignore[import-not-found]
        from harness_control.channels import EVT_ALL  # type: ignore[import-not-found]

        return Bus, EVT_ALL
    except Exception:
        return None, "evt.*"


class LoggingTee:
    """Subscribes to bus ``evt.*`` channels and fans out to configured sinks."""

    def __init__(
        self,
        *,
        bus: Optional[Any] = None,
        jsonl_path: str | Path,
        sinks: Optional[Iterable[_Sink]] = None,
        channel: Optional[str] = None,
    ) -> None:
        """Wire the tee.

        Args:
            bus: Spine bus instance (with ``.subscribe(channel, handler)``).
            jsonl_path: Path for the always-on JSONL writer.
            sinks: Extra sinks (WandbSink, HfSink, RosbagSink, ...).
            channel: Override channel pattern (defaults to ``EVT_ALL``).
        """
        _, default_channel = _spine_imports()
        self._bus = bus
        self._channel = channel or default_channel
        self.writer = JsonlWriter(jsonl_path)
        self._extra_sinks: list[_Sink] = list(sinks or [])
        self._stop_event = threading.Event()
        self._sub_token: Any = None

    # --- fan-out ------------------------------------------------------------

    def on_event(self, entry: Mapping[str, Any]) -> None:
        """Single fan-out callback; never lets a sink failure kill the tee."""
        try:
            self.writer.write(entry)
        except Exception as exc:  # pragma: no cover — IO failure path
            log.warning("LoggingTee: JSONL write failed (%s)", exc)
        for sink in self._extra_sinks:
            try:
                sink.handle(entry)
            except Exception as exc:  # pragma: no cover — sink failure path
                log.warning("LoggingTee: sink %s failed (%s)", type(sink).__name__, exc)

    # --- lifecycle ----------------------------------------------------------

    def run(self) -> None:
        """Subscribe and block until ``stop()`` is called."""
        if self._bus is None:
            log.info("LoggingTee: no bus provided — run() returns immediately.")
            return
        self._sub_token = self._bus.subscribe(self._channel, self.on_event)
        self._stop_event.wait()

    def stop(self) -> None:
        """Unsubscribe, flush JSONL, and stop every sink."""
        self._stop_event.set()
        if self._bus is not None and self._sub_token is not None:
            try:
                self._bus.unsubscribe(self._sub_token)
            except Exception:  # pragma: no cover — defensive
                pass
        try:
            self.writer.close()
        except Exception:  # pragma: no cover — defensive
            pass
        for sink in self._extra_sinks:
            try:
                sink.stop()
            except Exception:  # pragma: no cover — defensive
                pass

    # --- testing helpers ----------------------------------------------------

    def deliver(self, entry: Mapping[str, Any]) -> None:
        """Test-only: dispatch an event directly without a bus."""
        self.on_event(entry)
