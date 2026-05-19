"""harness.voice — call-and-response helpers for skills.

Every skill that wants to ask the operator something gets a single import:

    from harness.voice import ask_and_wait, say, listen_next

    answer = ask_and_wait("Which color block should I pick?", timeout_s=8)
    # → speaks the question via narrator-authoritative TTS, then bus_waits
    #   on the next ctl.voice.task / ctl.voice.command. Returns a dict:
    #     {"heard": "the red one",
    #      "verb":  None | "pause" | "stop" | ...,
    #      "kind":  "task" | "command" | "feedback" | "timeout"}

This module is intentionally thin — it just orchestrates the bus pattern that
voice_router populates. No STT or TTS engines here.
"""
from __future__ import annotations

import json
import os
import time
from typing import Optional

from harness.bus_log import get_logger

log = get_logger("harness.voice")

REDIS_URL = os.environ.get(
    "HARNESS_REDIS_URL", os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"))
TTS_CHANNEL = "/brain/tts"  # consumed by brain_client._speak; we use ::raw::
AUTHORITATIVE_PREFIX = "::raw::"


def _open_redis():
    try:
        import redis  # type: ignore
        r = redis.from_url(REDIS_URL, socket_connect_timeout=2.0,
                           socket_timeout=2.0)
        r.ping()
        return r
    except Exception as exc:
        log.warn("redis_unreachable", error=str(exc))
        return None


def say(text: str, authoritative: bool = True) -> bool:
    """Speak text via narrator-authoritative TTS. Returns True on publish.

    authoritative=True (default) prepends ::raw:: so brain_client speaks
    verbatim, bypassing the log-and-route path. Use authoritative=False to
    drop into the curated narrator stream instead (paraphrased, deduped).
    """
    try:
        import rclpy
        from rclpy.node import Node
        from std_msgs.msg import String
    except Exception as exc:
        log.error("rclpy_unavailable_for_say", error=str(exc))
        return False

    # Reuse global rclpy context if init'd, else init briefly.
    owns_rclpy = False
    if not rclpy.ok():
        rclpy.init(args=None)
        owns_rclpy = True
    node = Node("harness_voice_say")
    pub = node.create_publisher(String, TTS_CHANNEL, 10)
    msg = String()
    payload = (AUTHORITATIVE_PREFIX + text) if authoritative else text
    msg.data = payload
    # Wait briefly for a subscriber.
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and pub.get_subscription_count() == 0:
        rclpy.spin_once(node, timeout_sec=0.1)
    pub.publish(msg)
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    log.info("say", chars=len(text), authoritative=authoritative)
    node.destroy_node()
    if owns_rclpy:
        rclpy.shutdown()
    return True


def listen_next(timeout_s: float = 10.0,
                channels: Optional[list[str]] = None) -> dict:
    """Block until the next ctl.voice.* message arrives. Returns:
        {"heard": "<text>", "verb": "<action_or_None>",
         "kind": "task" | "command" | "feedback" | "timeout"}

    channels defaults to ['ctl.voice.task', 'ctl.voice.command',
    'ctl.voice.feedback'].
    """
    r = _open_redis()
    if r is None:
        return {"heard": "", "verb": None, "kind": "timeout"}
    chans = channels or ["ctl.voice.task", "ctl.voice.command",
                         "ctl.voice.feedback"]
    ps = r.pubsub(ignore_subscribe_messages=True)
    ps.subscribe(*chans)
    deadline = time.monotonic() + max(0.5, timeout_s)
    result = {"heard": "", "verb": None, "kind": "timeout"}
    try:
        while time.monotonic() < deadline:
            msg = ps.get_message(timeout=0.5)
            if not msg or msg.get("type") != "message":
                continue
            ch = msg.get("channel") or ""
            if isinstance(ch, bytes):
                ch = ch.decode()
            try:
                data = msg.get("data") or "{}"
                if isinstance(data, bytes):
                    data = data.decode()
                payload = json.loads(data)
            except Exception:
                continue
            if ch == "ctl.voice.task":
                result = {"heard": payload.get("prompt", ""),
                          "verb": None, "kind": "task"}
                break
            if ch == "ctl.voice.command":
                result = {"heard": payload.get("meta", {}).get("raw", ""),
                          "verb": payload.get("action"),
                          "kind": "command"}
                break
            if ch == "ctl.voice.feedback":
                result = {"heard": payload.get("detail", ""),
                          "verb": payload.get("verdict"),
                          "kind": "feedback"}
                break
    finally:
        try:
            ps.close()
        except Exception:
            pass
    log.info("listen_next", kind=result["kind"], verb=result["verb"],
             heard=result["heard"][:80])
    return result


def ask_and_wait(question: str, timeout_s: float = 10.0,
                 authoritative: bool = True) -> dict:
    """Speak `question` and block on the next ctl.voice.* response.

    Returns the same shape as listen_next. On timeout, the {kind:'timeout'}
    sentinel lets callers decide whether to retry, default-yes, or escalate.

    Convention recommendation: keep questions short (under 8 words) so the
    operator hears them quickly and can answer immediately. Long questions
    add latency before the operator even knows you're listening.
    """
    if question:
        say(question, authoritative=authoritative)
    return listen_next(timeout_s=timeout_s)
