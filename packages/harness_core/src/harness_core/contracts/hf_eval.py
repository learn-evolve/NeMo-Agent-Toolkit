"""HF eval manifest mirror for contracts/hf_eval_manifest.schema.json."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LessonsRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    trial_id: str | None = None
    ts: str | None = None
    outcome: str | None = None
    failure_mode: str | None = None
    summary: str | None = None
    proposal_kind: str | None = None
    proposal_name: str | None = None
    score: int | None = None
    model: str | None = None


class HFEvalManifest(BaseModel):
    """Manifest written beside one per-skill eval run before HF push."""

    model_config = ConfigDict(extra="forbid")
    skill: str
    ts_iso: str = Field(..., pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
    ts_unix: int
    harness_head: str | None
    skills_head: str | None
    prompt_summary: str
    outcome: Literal["PASS", "DEGRADED", "FAIL"]
    score: int = Field(..., ge=0, le=100)
    failure_mode: str | None
    scenario_count: int = Field(..., ge=0)
    bus_msg_count: int = Field(..., ge=0)
    frame_count: int = Field(..., ge=0)
    rosbag_clips: list[str] = Field(default_factory=list)
    lessons_record: LessonsRecord

