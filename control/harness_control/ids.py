"""ULID / experiment / trial / interrupt id helpers and bot-identity helpers."""

from __future__ import annotations

import os
from datetime import datetime, timezone

from ulid import ULID


def new_ulid() -> str:
    """Return a fresh ULID as a 26-char Crockford base32 string."""
    return str(ULID())


def _utc_compact(now: datetime | None = None) -> str:
    """Return UTC time as a compact ISO8601 string, e.g. 20260516T201030Z."""
    n = now if now is not None else datetime.now(timezone.utc)
    return n.strftime("%Y%m%dT%H%M%SZ")


def new_exp_id(now: datetime | None = None) -> str:
    """Return a new experiment id of the form exp-<utc-compact>."""
    return f"exp-{_utc_compact(now)}"


def new_trial_id(exp_id: str, n: int) -> str:
    """Return a trial id formatted as <exp_id>-<n:04d>."""
    return f"{exp_id}-{n:04d}"


def new_interrupt_id() -> str:
    """Return a fresh ULID-based interrupt id."""
    return new_ulid()


def bot_id() -> str:
    """Return this bot's id from HARNESS_BOT_ID (defaults to 'unknown-bot')."""
    return os.environ.get("HARNESS_BOT_ID", "unknown-bot")


def bot_display_name() -> str:
    """Return this bot's display name (used by TTS)."""
    return os.environ.get("HARNESS_BOT_DISPLAY_NAME", bot_id())


def peer_bot_ids() -> list[str]:
    """Return the list of configured peer bot ids (comma-separated env var)."""
    raw = os.environ.get("HARNESS_PEER_BOT_IDS", "")
    return [p.strip() for p in raw.split(",") if p.strip()]
