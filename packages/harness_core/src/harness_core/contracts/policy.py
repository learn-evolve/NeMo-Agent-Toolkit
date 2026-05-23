"""Policy defaults — typed view of contracts/policy.defaults.yaml.

Skills / agents / workflows read these at startup; per-trial overrides
flow through TrialSpec.conditions or HARNESS_* env vars.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class TrialPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_attempts: int = 3
    attempt_timeout_s: int = 30
    trial_timeout_s: int = 120
    perturb_xy_m: float = 0.02
    perturb_yaw_rad: float = 0.05
    retreat_m: float = 0.05
    llm_hint_after: int = 2


class MidPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_amend_hz: float = 2.0
    model: str = "${HARNESS_REASONING_MODEL}"
    buffer_log_lines: int = 32
    buffer_obs_seconds: float = 4.0
    tool_choice: str = "any"
    drop_in_flight_on_new_tick: bool = True
    cot_stream_to_annotate: bool = True


class HighTriggers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_when_no_plan: bool = True
    plan_on_rejected_streak: int = 3
    skill_author_on_failure_streak: int = 5
    postmortem_every_trial: bool = True


class HighPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = "${HARNESS_REASONING_MODEL}"
    max_tokens: int = 8192
    cache_control: str = "ephemeral"
    cot_stream_to_annotate: bool = True
    triggers: HighTriggers = Field(default_factory=HighTriggers)


class ExecutorPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amend_schema_ref: str
    reject_when_no_target: bool = True


class HFConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled_default: bool = True
    namespace_env: str = "HF_NAMESPACE"
    namespace_default: str = "innate-inc"
    repo_template: str = "skill-{skill}-episodes"
    commit_template: str = "exp-{exp_id} trial-{trial_id}"
    token_env: str = "HF_TOKEN"


class EpisodeClosePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wait_for_postmortem_s: float = 5.0
    hf: HFConfig = Field(default_factory=HFConfig)


class LogStreamPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode_root_env: str = "HARNESS_RUNS_ROOT"
    episode_root_default: str = "runs"
    flush_every_s: float = 1.0
    h5_chunk: int = 32


class PolicyDefaults(BaseModel):
    """The whole contracts/policy.defaults.yaml document."""

    model_config = ConfigDict(extra="forbid")
    trial: TrialPolicy = Field(default_factory=TrialPolicy)
    mid: MidPolicy = Field(default_factory=MidPolicy)
    high: HighPolicy = Field(default_factory=HighPolicy)
    executor: ExecutorPolicy
    episode_close: EpisodeClosePolicy = Field(default_factory=EpisodeClosePolicy)
    log_stream: LogStreamPolicy = Field(default_factory=LogStreamPolicy)


def _default_policy_path() -> Path:
    env = os.environ.get("HARNESS_POLICY_YAML")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[5]
    canonical = repo_root / "contracts" / "policy.defaults.yaml"
    if canonical.exists():
        return canonical
    raise FileNotFoundError(
        f"Could not locate policy.defaults.yaml. Set HARNESS_POLICY_YAML or restore {canonical}."
    )


@lru_cache(maxsize=4)
def load_policy(path: str | os.PathLike[str] | None = None) -> PolicyDefaults:
    file = Path(path) if path is not None else _default_policy_path()
    raw = yaml.safe_load(file.read_text()) or {}
    return PolicyDefaults(**raw)
