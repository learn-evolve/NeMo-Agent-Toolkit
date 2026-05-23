"""Small structured logger compatible with legacy skills."""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any


class BusLogger:
    def __init__(self, name: str) -> None:
        self.name = name

    def _write(self, level: str, event: str, **data: Any) -> None:
        row = {
            "ts": time.time(),
            "level": level,
            "agent": self.name,
            "event": event,
            "data": data,
        }
        print(json.dumps(row, separators=(",", ":"), default=str), flush=True)
        try:
            import redis  # type: ignore

            client = redis.Redis.from_url(
                os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0"),
                decode_responses=True,
                socket_timeout=0.2,
            )
            client.publish(
                "evt.log",
                json.dumps(
                    {
                        "ts": row["ts"],
                        "tier": "low",
                        "agent": self.name,
                        "event": event,
                        "data": {"level": level, **data},
                    },
                    separators=(",", ":"),
                    default=str,
                ),
            )
        except Exception:
            pass

    def debug(self, event: str, **data: Any) -> None:
        self._write("debug", event, **data)

    def info(self, event: str, **data: Any) -> None:
        self._write("info", event, **data)

    def warning(self, event: str, **data: Any) -> None:
        self._write("warning", event, **data)

    def warn(self, event: str, **data: Any) -> None:
        self.warning(event, **data)

    def error(self, event: str, **data: Any) -> None:
        self._write("error", event, **data)

    def exception(self, event: str, **data: Any) -> None:
        data.setdefault("exc_info", str(sys.exc_info()[1]))
        self._write("error", event, **data)


def get_logger(name: str) -> BusLogger:
    return BusLogger(name)
