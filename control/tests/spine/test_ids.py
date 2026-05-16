"""ULID / exp-id / trial-id helpers: uniqueness + format."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from harness_control.ids import (
    new_exp_id,
    new_interrupt_id,
    new_trial_id,
    new_ulid,
    peer_bot_ids,
)


_ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_EXP_RE = re.compile(r"^exp-\d{8}T\d{6}Z$")
_TRIAL_RE = re.compile(r"^exp-\d{8}T\d{6}Z-\d{4}$")


def test_new_ulid_format() -> None:
    """new_ulid() returns a 26-char Crockford ULID string."""
    u = new_ulid()
    assert _ULID_RE.match(u), u


def test_new_ulid_uniqueness() -> None:
    """100 fresh ULIDs are all distinct."""
    seen = {new_ulid() for _ in range(100)}
    assert len(seen) == 100


def test_new_exp_id_format() -> None:
    """new_exp_id() yields exp-<utc-compact>."""
    fixed = datetime(2026, 5, 16, 20, 10, 30, tzinfo=timezone.utc)
    assert new_exp_id(fixed) == "exp-20260516T201030Z"
    assert _EXP_RE.match(new_exp_id()), new_exp_id()


def test_new_trial_id_format() -> None:
    """new_trial_id pads `n` to 4 digits."""
    assert new_trial_id("exp-20260516T201030Z", 42) == "exp-20260516T201030Z-0042"
    assert _TRIAL_RE.match(new_trial_id("exp-20260516T201030Z", 7))


def test_new_interrupt_id_format() -> None:
    """new_interrupt_id() returns a ULID."""
    assert _ULID_RE.match(new_interrupt_id())


def test_peer_bot_ids_parses_csv(monkeypatch) -> None:
    """peer_bot_ids() splits the env var on commas and trims whitespace."""
    monkeypatch.setenv("HARNESS_PEER_BOT_IDS", "maurice-02, maurice-03 ,")
    assert peer_bot_ids() == ["maurice-02", "maurice-03"]
    monkeypatch.setenv("HARNESS_PEER_BOT_IDS", "")
    assert peer_bot_ids() == []
