"""HARNESS_* env-var settings. Defaults mirror `.env.example` exactly."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import ConfigError


def _harness_root() -> Path:
    """Return $HARNESS_ROOT or the repo root inferred from this file."""
    env = os.environ.get("HARNESS_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def _env_file_path() -> Path | None:
    """Return the .env file under HARNESS_ROOT, or None if absent."""
    candidate = _harness_root() / ".env"
    return candidate if candidate.is_file() else None


class Settings(BaseSettings):
    """Frozen, env-driven settings for the entire harness.

    Reads $HARNESS_ROOT/.env if present; env vars always win over the file.
    """

    model_config = SettingsConfigDict(
        env_prefix="HARNESS_",
        env_file=_env_file_path(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        frozen=True,
    )

    # Bot identity --------------------------------------------------------
    bot_id: str = "maurice-01"
    bot_display_name: str = "Maurice"
    peer_bot_ids: str = ""

    # Buses ---------------------------------------------------------------
    redis_url: str = "redis://127.0.0.1:6379/0"
    mqtt_url: str = ""
    mqtt_user: str = ""
    mqtt_pass_file: str = "state/secrets/mqtt.txt"
    shm_root: str = "/tmp/harness-shm"

    # LLM endpoints + models ---------------------------------------------
    ollama_url: str = "http://127.0.0.1:11434"
    fast_llm_model: str = "qwen2.5:3b"
    watcher_llm_model: str = "qwen2.5:3b"
    fast_llm_num_predict: int = 128
    fast_llm_temperature: float = 0.4
    fast_llm_grammar: Literal["outlines", "lm-format-enforcer", "none"] = "outlines"
    anthropic_api_key_file: str = "state/secrets/anthropic.txt"
    claude_planner_model: str = "claude-opus-4-7"
    claude_consolidator_model: str = "claude-opus-4-7"
    claude_triage_model: str = "claude-haiku-4-5-20251001"
    claude_feedback_model: str = "claude-haiku-4-5-20251001"
    codex_bin: str = "codex"
    codex_timeout_s: int = 900

    # Loop timing ---------------------------------------------------------
    reflexive_hz: int = 100
    fast_loop_hz: int = 10
    chunk_horizon_ms: int = 500
    llm_soft_budget_ms: int = 60
    llm_hard_budget_ms: int = 200
    plan_amend_hz: float = 2.0
    narration_hz: float = 0.5

    # Safety + cord -------------------------------------------------------
    safety_preset: Literal["minimal", "moderate", "strict"] = "minimal"
    cord_wrap_warn_rad: float = 12.566
    cord_wrap_abort_rad: float = 25.133
    safety_floor_z_m: float = 0.0
    obs_stale_ms: int = 200
    interrupt_hold_page_s: int = 120
    let_it_fail: int = 1

    # Retry policy --------------------------------------------------------
    skill_max_attempts: int = 20
    skill_attempt_timeout_s: int = 30
    skill_trial_timeout_s: int = 180
    retry_perturb_xy_m: float = 0.02
    retry_perturb_yaw_rad: float = 0.10
    retry_perturb_scale_with_attempt: int = 1
    retry_retreat_m: float = 0.10
    llm_hint_after_fails: int = 5
    refine_after_success: int = 1
    refine_passes: int = 5

    # Experiment + evolution ---------------------------------------------
    default_trials_per_exp: int = 50
    exp_mix_baseline: float = 0.6
    exp_mix_guided: float = 0.2
    exp_mix_exploratory: float = 0.2
    pr_delta_threshold_pp: int = 10
    branch_retention_days: int = 14
    bag_retention_days: int = 7

    # Episode mode + retention -------------------------------------------
    episode_mode: Literal["auto", "cheap", "rich"] = "auto"
    cheap_trials_per_skill: int = 200
    cheap_camera_fps: int = 3
    cheap_trace_sample_rate: float = 0.2
    rich_ram_tail_s: int = 15
    rich_camera_fps: int = 10

    # Voice ---------------------------------------------------------------
    tts_engine: Literal["piper", "xtts"] = "piper"
    tts_voice: str = "en_US-amy-medium"
    stt_engine: str = "whisper.cpp"
    stt_model: str = "base.en"
    wake_words: str = "Maurice,Both"

    # HF -----------------------------------------------------------------
    hf_push: int = 0
    hf_token_file: str = "state/secrets/hf.txt"
    hf_namespace: str = "innate-inc"
    hf_visibility: Literal["private", "public"] = "private"
    hf_dataset_prefix: str = "skill-"
    hf_model_prefix: str = "orchestrator-"

    # W&B ----------------------------------------------------------------
    wandb_api_key_file: str = "state/secrets/wandb.txt"
    wandb_project: str = "innate-evolution"
    wandb_entity: str = "innate-inc"

    # Rosbag uploads ------------------------------------------------------
    bag_store: Literal["b2", "s3", "hf-lfs", "local"] = "b2"
    bag_bucket: str = "innate-rosbags"
    b2_key_file: str = "state/secrets/b2.txt"

    # Cost guards ---------------------------------------------------------
    feedback_daily_tokens: int = 1_000_000
    claude_daily_usd: int = 10

    # Dev / debug ---------------------------------------------------------
    dry_run: str = ""
    log_level: Literal["debug", "info", "warn", "error"] = "info"
    trial_active_lock_ttl_s: int = 600

    # Convenience ---------------------------------------------------------
    root: str = Field(default_factory=lambda: str(_harness_root()))


@lru_cache(maxsize=1)
def settings() -> Settings:
    """Return the (cached) Settings singleton. Raises ConfigError on validation failure."""
    try:
        return Settings()
    except Exception as exc:  # pydantic ValidationError or env-file IO
        raise ConfigError(f"failed to load HARNESS_* settings: {exc}") from exc


def reset_settings_cache() -> None:
    """Drop the cached Settings (used by tests after monkey-patching env)."""
    settings.cache_clear()
