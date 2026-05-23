"""Behavior-tree contract mirror for contracts/bt.schema.json."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

BTNodeType = Literal[
    "sequence",
    "selector",
    "parallel",
    "retry",
    "inverter",
    "timeout",
    "always_success",
    "always_failure",
    "wait",
    "fake_motion",
    "service_check",
    "skill",
    "bus_emit",
    "bus_wait",
    "llm_decision",
    "subtree",
    "wait_seconds",
    "push_and_prune",
]


class BTNode(BaseModel):
    """One behavior-tree node.

    The JSON Schema carries per-node required-field precision. This model
    provides a typed in-process representation while tests keep the legacy
    schema as the strict wire validator.
    """

    model_config = ConfigDict(extra="forbid")
    type: BTNodeType
    name: str | None = None
    children: list[BTNode] | None = None
    child: BTNode | None = None
    policy: Literal["success_on_one", "success_on_all", "any", "all"] | None = None
    n: int | None = Field(default=None, ge=1)
    ticks: int | None = Field(default=None, ge=1)
    seconds: float | None = Field(default=None, ge=0.0)
    succeed_at_attempt: int | None = Field(default=None, ge=1)
    tick_cost: int | None = Field(default=None, ge=1)
    service: str | None = None
    pid_file: str | None = None
    skill: str | None = None
    args: list[str] | None = None
    timeout_s: float | None = Field(default=None, ge=0.1, le=600.0)
    channel: str | None = None
    payload: dict[str, Any] | None = None
    timeout_ticks: int | None = Field(default=None, ge=1)
    match: dict[str, Any] | None = None
    prompt: str | None = None
    output_schema_ref: str | None = None
    model: str | None = None
    cache_key: str | None = None
    path: str | None = None
    min_age_s: float | None = Field(default=None, ge=0.0)
    max_per_tick: int | None = Field(default=None, ge=1)
    require_confirm: bool | None = None
    dry_run: bool | None = None
    delete_h5_on_failure: bool | None = None


class BTRoot(BaseModel):
    """Behavior tree root document."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(..., ge=1)
    tree_id: str | None = None
    description: str | None = None
    root: BTNode


BTNode.model_rebuild()

