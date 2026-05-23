#!/usr/bin/env python3
"""Downsample redis-cli --csv psubscribe output for live robot debugging."""
from __future__ import annotations

import json
import sys
import time


KEEP_PREFIXES = (
    "ctl.trial.",
    "ctl.task.",
    "ctl.goal.",
    "ctl.plan.",
    "ctl.bt",
    "ctl.arm",
    "ctl.vlm",
    "evt.attempt.",
    "evt.task.",
    "evt.postmortem.",
    "evt.bt",
    "evt.skill.",
    "evt.plan.",
    "evt.arm.",
    "act.",
)

MIN_INTERVAL_S = {
    "evt.arm.mux.gate": 5.0,
    "evt.task.progress": 3.0,
}

last_print: dict[str, float] = {}


def compact_payload(text: str, limit: int = 900) -> str:
    try:
        obj = json.loads(text)
    except Exception:
        return text[:limit]
    if isinstance(obj, dict):
        for noisy in ("image", "image_b64", "frame", "data"):
            if noisy in obj and isinstance(obj[noisy], str) and len(obj[noisy]) > 120:
                obj[noisy] = f"<{len(obj[noisy])} chars>"
    out = json.dumps(obj, separators=(",", ":"), sort_keys=True)
    return out if len(out) <= limit else out[: limit - 3] + "..."


def should_keep(channel: str, payload: str) -> bool:
    if channel in MIN_INTERVAL_S:
        now = time.monotonic()
        prev = last_print.get(channel, 0.0)
        if now - prev < MIN_INTERVAL_S[channel]:
            return False
        last_print[channel] = now
        return True
    if channel == "evt.arm.mux.gate" and "no_candidate" in payload:
        return False
    return channel.startswith(KEEP_PREFIXES)


def main() -> int:
    pending: list[str] = []
    for raw_line in sys.stdin:
        line = raw_line.rstrip("\n")
        pending.append(line)
        if pending[0] == "pmessage" and len(pending) < 4:
            continue
        if pending[0] != "pmessage":
            pending = []
            continue
        _kind, _pattern, channel, payload = pending[:4]
        pending = pending[4:]
        if not should_keep(channel, payload):
            continue
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        print(f"{ts} {channel} {compact_payload(payload)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
