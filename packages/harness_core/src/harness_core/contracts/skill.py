"""Skill version manifest — mirror of contracts/skill_version.schema.json."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SkillAuthor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tier: Literal["mid", "high", "human"]
    agent: str
    model: str | None = None


class SkillRating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n_trials: int | None = None
    n_success: int | None = None
    success_rate: float | None = None
    median_attempt_s: float | None = None
    notes: str | None = None


class SkillVersion(BaseModel):
    """One row of a skill's leaderboard.jsonl / a per-version manifest.json."""

    model_config = ConfigDict(extra="forbid")
    skill: str
    version: str = Field(..., pattern=r"^v[0-9]{3,}$")
    ts: float
    author: SkillAuthor
    parent_version: str | None = None
    based_on_trials: list[str] = Field(default_factory=list)
    diff_summary: str | None = None
    takeaways: list[str] = Field(default_factory=list)
    rating: SkillRating | None = None
