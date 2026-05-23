"""Planner request/response — Pydantic mirrors of the JSON schemas.

Wire-compatible with contracts/plan_request.schema.json and
contracts/plan_response.schema.json.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PlanGoal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: str
    success_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class SkillManifest(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    version: str | None = None
    description: str | None = None
    params_schema_ref: str | None = None


class LogChunk(BaseModel):
    model_config = ConfigDict(extra="allow")
    since_ts: float | None = None
    events: list[dict[str, Any]] = Field(default_factory=list)
    annotations: list[dict[str, Any]] = Field(default_factory=list)
    last_results: list[dict[str, Any]] = Field(default_factory=list)


class InitialPlan(BaseModel):
    model_config = ConfigDict(extra="allow")
    plan_id: str | None = None
    trials: list[dict[str, Any]] = Field(default_factory=list)


class PlanRequest(BaseModel):
    """Input to the high-tier planner."""

    model_config = ConfigDict(extra="forbid")
    exp_id: str
    goal: PlanGoal
    initial_plan: InitialPlan | None = None
    log_chunk: LogChunk | None = None
    available_skills: list[SkillManifest]
    n_trials: int = Field(..., ge=1)
    n_chains_per_trial: int = Field(default=1, ge=1)
    diversify: bool = True


class SkillChainStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill: str
    skill_version: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    expected: dict[str, Any] = Field(default_factory=dict)
    success_criteria: list[str] = Field(default_factory=list)
    timeout_s: int = 30


class PlanTrial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trial_id: str
    intent: str | None = None
    skill_chain: list[SkillChainStep] = Field(..., min_length=1)
    conditions: dict[str, Any] | None = None
    rationale: str | None = None
    timeout_s: int = 60


class PlanResponse(BaseModel):
    """Output of the high-tier planner."""

    model_config = ConfigDict(extra="forbid")
    plan_id: str
    exp_id: str
    rationale: str | None = None
    trials: list[PlanTrial] = Field(..., min_length=1)
