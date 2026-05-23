"""harness.vlm_log — uniform VLM-call logger.

Every skill that calls a Vision-Language Model emits a structured record
that the bag-recorder captures (so the prompt + response + scene summary
+ invocation timestamp are time-synced to the rest of the trial's
sensor + control data).

Public API:

    from harness.vlm_log import emit_call

    emit_call(
        skill="inspect_scene",
        prompt=<full prompt string>,
        response_summary=<full or summary response string>,
        mode="scene_summary",       # see MODES below
        trial_id=trial_id,          # optional
        frame_paths=[...],          # optional, paths to images sent
        latency_s=0.92,             # optional
        model="claude-sonnet-4-5",  # optional
    )

The function:
  1. Publishes a compact JSON envelope (summaries + sha256 hashes — not
     the full text) to the ROS2 topic `/brain/vlm/call` as
     std_msgs/String, with `header.stamp = ros_clock.now()` so bagged
     records align with other time-synched topics.
  2. Mirrors the same envelope to the Redis channel `evt.vlm.call` so
     Redis-only consumers (log-stream, narrator, the harness dashboard)
     also see it.
  3. Dumps the full prompt + response text to a per-call file under
     `$HARNESS_ROOT/runs/_logs/vlm/<ts>-<skill>-<hash>.txt` for forensic
     lookup. Only the file path + hashes are on the bus.

All three sinks are best-effort. If rclpy is unavailable we fall back to
Redis-only. If Redis is unavailable we fall back to file-only. If even
the file write fails we narrate `vlm.log.publish_failed` and continue —
the caller's hot path never sees an exception from this module.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional

# ---------------------------------------------------------------------------
# Paths + constants
# ---------------------------------------------------------------------------

_HARNESS_ROOT = Path(os.environ.get(
    "HARNESS_ROOT", Path.home() / ".learning-harness"))
_LOG_DIR = _HARNESS_ROOT / "runs" / "_logs" / "vlm"

ROS_TOPIC = "/brain/vlm/call"
REDIS_CHANNEL = "evt.vlm.call"

VALID_MODES = (
    "scene_summary",
    "object_detection",
    "depth_correction",
    "labeling",
    "critic",
)

PROMPT_SUMMARY_CHARS = 200
RESPONSE_SUMMARY_CHARS = 300
HASH_BYTES = 16  # sha256[:16] hex chars

# ---------------------------------------------------------------------------
# Lazy singletons
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_redis_client: Any = None
_redis_tried = False
_ros_pub: Any = None
_ros_node: Any = None
_ros_clock: Any = None
_ros_tried = False
_ros_String: Any = None


def _redis() -> Any:
    """Best-effort cached Redis client. Returns None when unreachable."""
    global _redis_client, _redis_tried
    if _redis_client is not None:
        return _redis_client
    if _redis_tried:
        return None
    _redis_tried = True
    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        return None
    url = os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")
    try:
        client = redis.Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=0.25)
        _redis_client = client
        return client
    except Exception:
        return None


def _ros_publisher() -> Any:
    """Best-effort cached rclpy publisher on /brain/vlm/call.

    We piggyback on whatever rclpy context already exists in the calling
    process (most VLM-callers already run inside a rclpy node). If rclpy
    is not initialised here, we create a private node lazily; the node
    survives for the life of the process.
    """
    global _ros_pub, _ros_node, _ros_clock, _ros_tried, _ros_String
    if _ros_pub is not None:
        return _ros_pub
    if _ros_tried:
        return None
    _ros_tried = True
    try:
        import rclpy  # type: ignore[import-not-found]
        from rclpy.node import Node  # type: ignore[import-not-found]
        from std_msgs.msg import String  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        if not rclpy.ok():
            rclpy.init(args=None)
        node = Node("harness_vlm_log_publisher")
        pub = node.create_publisher(String, ROS_TOPIC, 10)
        _ros_node = node
        _ros_pub = pub
        _ros_clock = node.get_clock()
        _ros_String = String
        return pub
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _sha256_short(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", errors="replace")).hexdigest()[:HASH_BYTES]


def _summary(s: str, n: int) -> str:
    s = s or ""
    if len(s) <= n:
        return s
    return s[:n]


def _ros_stamp_ns() -> int:
    """ROS clock now in nanoseconds; falls back to wall time if unavailable."""
    try:
        if _ros_clock is not None:
            return int(_ros_clock.now().nanoseconds)
    except Exception:
        pass
    return int(time.time() * 1e9)


def _dump_full_text(ts_iso: str, skill: str, prompt_hash: str,
                    prompt: str, response: str,
                    extra: dict) -> Optional[str]:
    """Write the full prompt + response to a forensic file.

    Returns the absolute path on success, or None on failure.
    """
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        # Filesystem-safe timestamp slug.
        slug_ts = ts_iso.replace(":", "").replace("-", "").replace(".", "")
        fname = f"{slug_ts}-{skill}-{prompt_hash}.txt"
        path = _LOG_DIR / fname
        with path.open("w", encoding="utf-8") as fh:
            fh.write(f"# vlm_log forensic dump\n")
            fh.write(json.dumps(extra, indent=2, sort_keys=True))
            fh.write("\n\n--- PROMPT ---\n")
            fh.write(prompt or "")
            fh.write("\n\n--- RESPONSE ---\n")
            fh.write(response or "")
            fh.write("\n")
        return str(path)
    except Exception:
        return None


def _narrate_failure(skill: str, why: str) -> None:
    """Best-effort narration of a publish failure. Never raises."""
    try:
        # Avoid importing Narration at module import time — it itself imports
        # redis lazily. We only need a single stderr line + an evt.log echo.
        sys.stderr.write(
            f"[vlm_log] {skill}: vlm.log.publish_failed reason={why}\n")
        sys.stderr.flush()
    except Exception:
        pass
    r = _redis()
    if r is None:
        return
    try:
        r.publish("evt.log", json.dumps({
            "ts": time.time(),
            "tier": "low",
            "agent": skill,
            "event": "vlm.log.publish_failed",
            "data": {"reason": why},
        }, separators=(",", ":")))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def emit_call(
    skill: str,
    *,
    prompt: str,
    response_summary: str,
    mode: str = "scene_summary",
    trial_id: Optional[str] = None,
    frame_paths: Optional[List[str]] = None,
    latency_s: Optional[float] = None,
    model: Optional[str] = None,
) -> None:
    """Emit a uniform VLM-call record.

    Never raises; narrates `vlm.log.publish_failed` on any sink failure.
    """
    try:
        prompt = "" if prompt is None else str(prompt)
        response = "" if response_summary is None else str(response_summary)

        if mode not in VALID_MODES:
            # Don't reject — accept the caller's mode string but tag it.
            tagged_mode = mode
        else:
            tagged_mode = mode

        now = time.time()
        ts_iso = datetime.fromtimestamp(now, tz=timezone.utc).isoformat()
        prompt_hash = _sha256_short(prompt)
        response_hash = _sha256_short(response)
        stamp_ns = _ros_stamp_ns()

        record = {
            "ts_iso": ts_iso,
            "ros_stamp_ns": stamp_ns,
            "skill": skill,
            "mode": tagged_mode,
            "trial_id": trial_id,
            "model": model,
            "prompt_summary": _summary(prompt, PROMPT_SUMMARY_CHARS),
            "prompt_hash": prompt_hash,
            "response_summary": _summary(response, RESPONSE_SUMMARY_CHARS),
            "response_hash": response_hash,
            "frame_paths": list(frame_paths or []),
            "latency_s": (float(latency_s) if latency_s is not None else None),
        }

        # Forensic dump (full text). This is also where the bus record's
        # consumer can look up the un-truncated prompt/response.
        full_path = _dump_full_text(
            ts_iso=ts_iso, skill=skill,
            prompt_hash=prompt_hash, prompt=prompt, response=response,
            extra={k: v for k, v in record.items()
                   if k not in ("prompt_summary", "response_summary")},
        )
        if full_path:
            record["forensic_path"] = full_path

        payload = json.dumps(record, separators=(",", ":"))

        # ---- ROS publish (best-effort) --------------------------------
        ros_ok = False
        try:
            with _lock:
                pub = _ros_publisher()
            if pub is not None and _ros_String is not None:
                msg = _ros_String()
                msg.data = payload
                pub.publish(msg)
                ros_ok = True
        except Exception:
            ros_ok = False

        # ---- Redis publish (best-effort) ------------------------------
        redis_ok = False
        r = _redis()
        if r is not None:
            try:
                r.publish(REDIS_CHANNEL, payload)
                redis_ok = True
            except Exception:
                redis_ok = False

        if not ros_ok and not redis_ok:
            _narrate_failure(skill, "no_sink_reachable")
    except Exception as exc:  # ultra-defensive — never raise
        _narrate_failure(skill, f"unexpected:{type(exc).__name__}")
