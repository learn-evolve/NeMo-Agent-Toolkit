"""Env overrides + defaults round-trip through Settings()."""

from __future__ import annotations

import pytest

from harness_control.config import Settings, reset_settings_cache, settings


def test_defaults_match_env_example() -> None:
    """A subset of defaults must match `.env.example` verbatim."""
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.redis_url == "redis://127.0.0.1:6379/0"
    assert s.shm_root == "/tmp/harness-shm"
    assert s.reflexive_hz == 100
    assert s.fast_loop_hz == 10
    assert s.chunk_horizon_ms == 500
    assert s.safety_preset == "minimal"
    assert s.skill_max_attempts == 20
    assert s.skill_attempt_timeout_s == 30
    assert s.episode_mode == "auto"
    assert s.tts_engine == "piper"
    assert s.log_level == "info"


def test_env_override_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    """A HARNESS_* env var beats the default."""
    monkeypatch.setenv("HARNESS_FAST_LOOP_HZ", "25")
    monkeypatch.setenv("HARNESS_SAFETY_PRESET", "strict")
    monkeypatch.setenv("HARNESS_TTS_ENGINE", "xtts")
    reset_settings_cache()
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.fast_loop_hz == 25
    assert s.safety_preset == "strict"
    assert s.tts_engine == "xtts"


def test_settings_singleton_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """settings() returns the same instance until reset_settings_cache()."""
    monkeypatch.delenv("HARNESS_FAST_LOOP_HZ", raising=False)
    reset_settings_cache()
    s1 = settings()
    s2 = settings()
    assert s1 is s2
    reset_settings_cache()
    s3 = settings()
    assert s3 is not s1


def test_frozen_settings_rejects_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings is frozen — assignment raises."""
    reset_settings_cache()
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(Exception):
        s.fast_loop_hz = 99  # type: ignore[misc]
