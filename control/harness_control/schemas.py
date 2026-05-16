"""Canonical pydantic v2 schemas for the harness.

Sources:
- §8 ObservationFrame, Action, Plan, TrialSpec, TrialResult, ExperimentPlan, Episode, LogEntry
- §25 NarrationEvent
- §28.1 PlanVersion
- §35.10 Interrupt log events
- §38 Skill ABC supporting types (SkillRequires, Perception, AttemptPlan, RetryPolicy, AttemptOutcome)
"""

from __future__ import annotations

import hashlib
from enum import IntEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ---------------------------------------------------------------------------
# Literal aliases (use pydantic's Literal handling for enum-like strings)
# ---------------------------------------------------------------------------

LogLevel = Literal["debug", "info", "warn", "error"]
ActionKind = Literal["joint", "cartesian", "twist", "primitive", "safety_retreat"]
ActionSource = Literal["fast_llm", "skill", "vla", "replan_hint", "user_directive"]
PlanPhase = Literal["approach", "grasp", "lift", "place", "retract"]
OutcomeKind = Literal[
    "success",
    "failure_timeout",
    "failure_safety",
    "failure_exception",
    "failure_max_retries",
    "failure_aborted",
]
AttemptOutcomeKind = Literal["success", "failure", "timeout"]
PlanIssuer = Literal["skill", "fast_llm", "claude", "user_directive"]
ExitMode = Literal["H", "R", "S", "A"]
DecelProfile = Literal[
    "max_torque_brake",
    "smooth_50ms",
    "decel_200ms",
    "retreat_to_safe",
    "settle_chunk",
    "no_decel",
]
NarrationUrgency = Literal["routine", "correct", "abort"]
EpisodeMode = Literal["auto", "cheap", "rich"]
PeerRole = Literal["worker", "watcher", "idle", "negotiating"]
SafetyVerdictKind = Literal["ok", "clip", "abort", "warn"]
CordStateKind = Literal["ok", "warn", "abort"]
ReferenceKind = Literal["trial", "episode", "doc", "obs"]


class _Frozen(BaseModel):
    """Base for value-style models with assignment validation."""

    model_config = ConfigDict(
        validate_assignment=True,
        extra="forbid",
    )


# ---------------------------------------------------------------------------
# §8.1 ObservationFrame
# ---------------------------------------------------------------------------


class Proprio(_Frozen):
    """Joint positions/velocities plus optional 6-axis force/torque."""

    qpos: list[float]
    qvel: list[float]
    ft: list[float] | None = None


class ImageRef(_Frozen):
    """Reference to an image written to shm (path-by-reference)."""

    cam: str
    path: str
    width: int | None = None
    height: int | None = None


class ObservationFrame(_Frozen):
    """One tick of robot observations (proprio + image refs + extras)."""

    trial_id: str
    t_robot: float
    t_wall: float
    seq: int
    proprio: Proprio
    images: dict[str, str] = Field(default_factory=dict)
    semantic: dict[str, Any] | None = None
    extras: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# §8.2 Action + chunk
# ---------------------------------------------------------------------------


class Action(_Frozen):
    """One robot action target. `vec`'s dimension depends on `kind`."""

    trial_id: str
    seq: int
    kind: ActionKind
    vec: list[float] = Field(default_factory=list)
    primitive: dict[str, Any] | None = None
    ttl_ms: int = 200
    source: ActionSource = "skill"
    rationale: str | None = None


class ChunkTarget(_Frozen):
    """One step inside an ActionChunk (relative offset within chunk horizon)."""

    dt_ms: int
    kind: ActionKind
    vec: list[float] = Field(default_factory=list)


class ActionChunk(_Frozen):
    """A short sequence of action targets emitted by the executor."""

    chunk_id: str
    trial_id: str
    plan_id: str
    plan_version: int
    issued_at_seq: int
    horizon_ms: int = 500
    targets: list[ChunkTarget] = Field(default_factory=list)
    source: ActionSource = "fast_llm"


# ---------------------------------------------------------------------------
# §8.3 Plan + §28.1 PlanVersion
# ---------------------------------------------------------------------------


class Plan(_Frozen):
    """A skill-level plan: phase + waypoints + success predicate."""

    trial_id: str
    issued_t_robot: float
    phase: PlanPhase
    horizon_s: float = 3.0
    waypoints: list[list[float]] = Field(default_factory=list)
    success_predicate: str


class PlanVersion(_Frozen):
    """One revision of a plan within a trial's plan lineage (§28.1)."""

    plan_id: str
    version: int
    parent_version: int | None = None
    trial_id: str
    issued_at_seq: int
    issued_by: PlanIssuer
    reason: str | None = None
    diff: dict[str, Any] = Field(default_factory=dict)
    applied: bool = False
    rejected_reason: str | None = None


# ---------------------------------------------------------------------------
# §8.4 TrialSpec / TrialResult
# ---------------------------------------------------------------------------


class TrialSpec(_Frozen):
    """A single trial Claude (or the planner) issues to the runner."""

    trial_id: str
    skill: str
    skill_version: str
    conditions: dict[str, Any] = Field(default_factory=dict)
    timeout_s: int = 45
    success_criteria_ref: str | None = None


class TrialResult(_Frozen):
    """The post-trial summary the runner publishes back to the store."""

    trial_id: str
    outcome: OutcomeKind
    duration_s: float
    metrics: dict[str, float] = Field(default_factory=dict)
    episode_path: str | None = None
    rosbag_path: str | None = None
    video_paths: list[str] = Field(default_factory=list)
    replan_count: int = 0
    judge_notes: str | None = None


# ---------------------------------------------------------------------------
# §8.5 ExperimentPlan + ExperimentMix
# ---------------------------------------------------------------------------


class ExperimentMix(_Frozen):
    """Fraction of trials drawn from each policy (baseline / guided / exploratory)."""

    baseline: float = 0.6
    guided: float = 0.2
    exploratory: float = 0.2


class ExperimentPlan(_Frozen):
    """Claude's plan for an experiment: skill + intent + trial list."""

    exp_id: str
    skill: str
    baseline_skill_version: str
    intent: str
    trials: list[TrialSpec] = Field(default_factory=list)
    mix: ExperimentMix = Field(default_factory=ExperimentMix)
    success_threshold: float = 0.6
    n_eval_trials: int = 20
    branch: str
    claude_model: str
    issued_at: str


# ---------------------------------------------------------------------------
# §8.6 Episode (file-ref pointer; the .h5 lives in innate-os)
# ---------------------------------------------------------------------------


class Episode(_Frozen):
    """A pointer to the canonical innate-os HDF5 episode plus its attrs."""

    trial_id: str
    exp_id: str
    skill: str
    skill_version: str
    outcome: OutcomeKind
    conditions: dict[str, Any] = Field(default_factory=dict)
    episode_path: str
    n_steps: int | None = None


# ---------------------------------------------------------------------------
# §8.7 LogEntry
# ---------------------------------------------------------------------------


class LogEntry(_Frozen):
    """One line of one log file (JSONL). §8.7 / §32.6 fixed-slots."""

    ts: str
    level: LogLevel = "info"
    comp: str
    exp_id: str | None = None
    trial_id: str | None = None
    event: str
    data: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# §25 NarrationEvent
# ---------------------------------------------------------------------------


class NarrationCorrections(_Frozen):
    """Numeric corrections + warnings the watcher attaches to a narration."""

    ee_translation_m: list[float] | None = None
    ee_rotation_rpy: list[float] | None = None
    joint_deltas_rad: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    abort: bool = False


class NarrationReference(_Frozen):
    """A 'check your logs' reference attached to a NarrationEvent."""

    kind: ReferenceKind
    id: str | None = None
    path: str | None = None
    reason: str | None = None


class NarrationTrace(_Frozen):
    """Provenance of a NarrationEvent (watcher's obs seq + model + frame)."""

    watcher_obs_seq: int | None = None
    vlm_model: str | None = None
    frame_path: str | None = None


class NarrationEvent(_Frozen):
    """One emission from the watcher to the worker (§25.2)."""

    id: str
    src: str
    dst: str
    ts: float
    valid_until_seq: int | None = None
    urgency: NarrationUrgency = "routine"
    confidence: float = 0.5
    narration: str
    corrections: NarrationCorrections = Field(default_factory=NarrationCorrections)
    references: list[NarrationReference] = Field(default_factory=list)
    trace: NarrationTrace = Field(default_factory=NarrationTrace)
    turn_request: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# §35 Interrupts
# ---------------------------------------------------------------------------


class InterruptLevel(IntEnum):
    """§35.1 authority ladder. Higher levels preempt lower ones."""

    HARDWARE = 0
    SAFETY = 1
    PEER_ABORT = 2
    USER_ABORT = 3
    SYSTEM_FAULT = 4
    TASK_FAILURE = 5
    TASK_SUCCESS = 6
    USER_DIRECTIVE = 7
    PEER_TURN = 8
    PLAN_AMENDMENT = 9


class Interrupt(_Frozen):
    """An interrupt event (§35.10). `id` links fired/progressed/resolved."""

    id: str = Field(default_factory=lambda: __import__("harness_control.ids", fromlist=["new_interrupt_id"]).new_interrupt_id())
    level: InterruptLevel
    source: str
    cause: str
    cause_hash: str | None = None
    state: dict[str, Any] = Field(default_factory=dict)
    exit_mode: ExitMode | None = None
    decel_profile: DecelProfile | None = None
    recovery: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _derive_cause_hash(self) -> "Interrupt":
        """Auto-derive `cause_hash` as sha1(cause)[:16] when omitted."""
        if self.cause_hash is None:
            digest = hashlib.sha1(self.cause.encode()).hexdigest()[:16]
            # bypass validate_assignment to avoid re-running this validator
            object.__setattr__(self, "cause_hash", digest)
        return self


# ---------------------------------------------------------------------------
# §38 Skill ABC supporting types
# ---------------------------------------------------------------------------


class SkillRequires(_Frozen):
    """What a skill needs at runtime (peer mode + optional add-ons)."""

    peer: Literal["solo", "worker_only", "watcher_only", "swarm"] = "solo"
    uses: list[Literal["vlm", "vla", "fast_llm", "tactile"]] = Field(default_factory=list)


class Perception(_Frozen):
    """A skill's perceive() output: a free-form dict of named percepts."""

    fields: dict[str, Any] = Field(default_factory=dict)


class AttemptPlan(_Frozen):
    """The skill's plan() output for one attempt (deterministic structure)."""

    strategy: str
    target: list[float] = Field(default_factory=list)
    approach_height: float | None = None
    speed: float | None = None
    extras: dict[str, Any] = Field(default_factory=dict)


class AttemptOutcome(_Frozen):
    """Outcome of one attempt (§38.8)."""

    attempt: int
    outcome: AttemptOutcomeKind
    reason: str | None = None
    strategy: str
    plan: AttemptPlan
    perturbation: dict[str, Any] = Field(default_factory=dict)
    duration_s: float
    ticks: int
    fast_llm_residuals: int = 0
    peer_narrations_consumed: int = 0
    trajectory_hash: str | None = None


class Outcome(_Frozen):
    """A trial-level outcome (typed wrapper over OutcomeKind + plan ref)."""

    kind: OutcomeKind
    plan: AttemptPlan | None = None
    reason: str | None = None


class RetryDecision(_Frozen):
    """Returned by skill.on_attempt_end (§38.1)."""

    retry: bool
    strategy: str | None = None
    perturbation_scale: float | None = None
    perturbation: dict[str, Any] | None = None
    stop_after: int | None = None


class RetryPolicy(_Frozen):
    """§38.4 retry-policy defaults; selectively overridden in skill metadata."""

    max_mechanical: int = 3
    max_with_substrategy: int = 6
    llm_hint_after: int = 5
    perturb_xy_m: float = 0.02
    perturb_yaw_rad: float = 0.10
    perturb_scale_grows: bool = True
    retreat_m: float = 0.10
    reset_between_attempts: bool = False
    max_total_attempts: int = 20
    attempt_timeout_s: float = 30.0
    trial_timeout_s: float = 180.0


# ---------------------------------------------------------------------------
# Safety / cord helpers
# ---------------------------------------------------------------------------


class SafetyVerdict(_Frozen):
    """Result of safety_envelope.check(action) (§35 supporting type)."""

    verdict: SafetyVerdictKind
    reason: str | None = None
    clipped_vec: list[float] | None = None

    @classmethod
    def ok(cls, reason: str | None = None) -> "SafetyVerdict":
        """Build a `verdict='ok'` SafetyVerdict."""
        return cls(verdict="ok", reason=reason)

    @classmethod
    def warn(cls, reason: str | None = None) -> "SafetyVerdict":
        """Build a `verdict='warn'` SafetyVerdict."""
        return cls(verdict="warn", reason=reason)

    @classmethod
    def abort(cls, reason: str | None = None, clipped_vec: list[float] | None = None) -> "SafetyVerdict":
        """Build a `verdict='abort'` SafetyVerdict."""
        return cls(verdict="abort", reason=reason, clipped_vec=clipped_vec)

    @classmethod
    def clip(cls, clipped_vec: list[float], reason: str | None = None) -> "SafetyVerdict":
        """Build a `verdict='clip'` SafetyVerdict with a fallback target."""
        return cls(verdict="clip", reason=reason, clipped_vec=clipped_vec)


class CordState(_Frozen):
    """Aggregate cord-wrap state used by the safety envelope."""

    state: CordStateKind
    wrap_rad: float
    base_yaw_rad: float | None = None
    last_reset_t: float | None = None
