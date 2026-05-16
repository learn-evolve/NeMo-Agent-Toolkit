"""In-memory test bus, fake clock, scratch-dir fixture, and sample-payload factories.

Used by every downstream agent's tests; never imported in prod paths.
"""

from __future__ import annotations

import fnmatch
import os
import tempfile
import time
from collections import deque
from typing import Any, Iterator

try:  # pragma: no cover — pytest is an optional dev dep
    import pytest
except Exception:  # pragma: no cover
    pytest = None  # type: ignore[assignment]

from .errors import BusError
from .ids import new_exp_id, new_interrupt_id, new_trial_id, new_ulid
from .schemas import (
    Action,
    ActionChunk,
    AttemptOutcome,
    AttemptPlan,
    ChunkTarget,
    CordState,
    Episode,
    ExperimentMix,
    ExperimentPlan,
    ImageRef,
    Interrupt,
    InterruptLevel,
    LogEntry,
    NarrationCorrections,
    NarrationEvent,
    NarrationReference,
    NarrationTrace,
    ObservationFrame,
    Outcome,
    Perception,
    Plan,
    PlanVersion,
    Proprio,
    RetryDecision,
    RetryPolicy,
    SafetyVerdict,
    SkillRequires,
    TrialResult,
    TrialSpec,
)


# ---------------------------------------------------------------------------
# FakeClock
# ---------------------------------------------------------------------------


class FakeClock:
    """A controllable clock: `now()` returns the value last set or advanced to."""

    def __init__(self, start: float = 0.0) -> None:
        """Initialize the clock at `start` (unix seconds)."""
        self._t = float(start)

    def now(self) -> float:
        """Return the current fake time."""
        return self._t

    def advance(self, dt: float) -> float:
        """Move the clock forward by `dt` seconds; return the new value."""
        self._t += float(dt)
        return self._t

    def set(self, t: float) -> None:
        """Pin the clock to `t`."""
        self._t = float(t)


# ---------------------------------------------------------------------------
# InMemoryBus
# ---------------------------------------------------------------------------


class _Subscriber:
    """One pattern subscription with a bounded FIFO of pending messages."""

    __slots__ = ("pattern", "queue")

    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        self.queue: deque[tuple[str, dict[str, Any]]] = deque()


class InMemoryBus:
    """Synchronous in-process Bus impl backed by dicts + queues; glob via fnmatch."""

    def __init__(self) -> None:
        """Create an empty bus."""
        self._kv: dict[str, dict[str, Any]] = {}
        self._kv_expiry: dict[str, float] = {}
        self._locks: dict[str, float] = {}
        self._subs: list[_Subscriber] = []
        self._closed: bool = False
        self._now = time.monotonic
        self.published: list[tuple[str, dict[str, Any]]] = []

    # -- pubsub -----------------------------------------------------------

    def publish(self, channel: str, payload: dict[str, Any]) -> int:
        """Deliver `payload` to every subscription whose pattern matches `channel`."""
        if self._closed:
            raise BusError("publish on closed bus")
        if not isinstance(payload, dict):
            raise BusError(f"payload must be dict, got {type(payload).__name__}")
        self.published.append((channel, dict(payload)))
        delivered = 0
        for sub in self._subs:
            if fnmatch.fnmatchcase(channel, sub.pattern):
                sub.queue.append((channel, dict(payload)))
                delivered += 1
        return delivered

    def psubscribe(self, pattern: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield queued messages for `pattern`. Non-blocking; stops when the queue drains.

        Note: this is the "drain what's pending" semantic that suits unit tests.
        Real Redis subs block on Pubsub.listen(); use that in prod.
        """
        if self._closed:
            raise BusError("psubscribe on closed bus")
        sub = _Subscriber(pattern)
        self._subs.append(sub)

        def _gen() -> Iterator[tuple[str, dict[str, Any]]]:
            while sub.queue:
                yield sub.queue.popleft()

        return _gen()

    # -- key/value --------------------------------------------------------

    def get(self, key: str) -> dict[str, Any] | None:
        """Return the value at `key`, or None if missing or expired."""
        self._expire_one(key)
        return self._kv.get(key)

    def set(self, key: str, value: dict[str, Any], ttl_s: float | None = None) -> None:
        """Store `value` at `key`; optionally expire after `ttl_s`."""
        if self._closed:
            raise BusError("set on closed bus")
        self._kv[key] = dict(value)
        if ttl_s is not None:
            self._kv_expiry[key] = self._now() + float(ttl_s)
        else:
            self._kv_expiry.pop(key, None)

    def lock_ttl(self, key: str, seconds: float) -> bool:
        """Acquire a TTL'd lock; return True iff acquired (NX-like semantics)."""
        if self._closed:
            raise BusError("lock_ttl on closed bus")
        now = self._now()
        held_until = self._locks.get(key)
        if held_until is not None and held_until > now:
            return False
        self._locks[key] = now + float(seconds)
        return True

    def close(self) -> None:
        """Release every resource held by the bus."""
        self._kv.clear()
        self._kv_expiry.clear()
        self._locks.clear()
        self._subs.clear()
        self._closed = True

    # -- internals --------------------------------------------------------

    def _expire_one(self, key: str) -> None:
        exp = self._kv_expiry.get(key)
        if exp is not None and exp <= self._now():
            self._kv.pop(key, None)
            self._kv_expiry.pop(key, None)


# ---------------------------------------------------------------------------
# scratch_dir pytest fixture
# ---------------------------------------------------------------------------

if pytest is not None:  # pragma: no branch

    @pytest.fixture
    def scratch_dir() -> Iterator[str]:
        """Yield an absolute path to a fresh temp directory; remove it at teardown."""
        with tempfile.TemporaryDirectory(prefix="harness-scratch-") as path:
            yield os.path.abspath(path)


# ---------------------------------------------------------------------------
# Sample-payload factories — one per schema, used by tests
# ---------------------------------------------------------------------------


def sample_proprio() -> Proprio:
    """Return a sample Proprio."""
    return Proprio(qpos=[0.0, 0.1, -0.2, 0.0, 0.0, 0.0], qvel=[0.0] * 6, ft=[0.0] * 6)


def sample_image_ref() -> ImageRef:
    """Return a sample ImageRef."""
    return ImageRef(cam="cam_1", path="/tmp/harness-shm/sample/0001.jpg", width=640, height=480)


def sample_observation_frame() -> ObservationFrame:
    """Return a sample ObservationFrame."""
    exp = new_exp_id()
    return ObservationFrame(
        trial_id=new_trial_id(exp, 1),
        t_robot=12.345,
        t_wall=1715890245.123,
        seq=247,
        proprio=sample_proprio(),
        images={"cam_1": "/tmp/harness-shm/sample/0247.jpg"},
        semantic=None,
        extras={},
    )


def sample_action() -> Action:
    """Return a sample Action."""
    return Action(
        trial_id="exp-20260516T201030Z-0042",
        seq=247,
        kind="joint",
        vec=[0.0, 0.1, -0.2, 0.0, 0.0, 0.0],
        ttl_ms=200,
        source="skill",
    )


def sample_chunk_target() -> ChunkTarget:
    """Return a sample ChunkTarget."""
    return ChunkTarget(dt_ms=50, kind="joint", vec=[0.0, 0.1, -0.2, 0.0, 0.0, 0.0])


def sample_action_chunk() -> ActionChunk:
    """Return a sample ActionChunk with one step."""
    return ActionChunk(
        chunk_id=new_ulid(),
        trial_id="exp-20260516T201030Z-0042",
        plan_id=new_ulid(),
        plan_version=1,
        issued_at_seq=247,
        horizon_ms=500,
        targets=[sample_chunk_target()],
        source="fast_llm",
    )


def sample_plan() -> Plan:
    """Return a sample Plan."""
    return Plan(
        trial_id="exp-20260516T201030Z-0042",
        issued_t_robot=12.0,
        phase="approach",
        horizon_s=3.0,
        waypoints=[[0.3, -0.1, 0.05, 0.0, 0.0, 0.0]],
        success_predicate="object.lifted && ee.z > 0.4",
    )


def sample_plan_version() -> PlanVersion:
    """Return a sample PlanVersion."""
    return PlanVersion(
        plan_id=new_ulid(),
        version=7,
        parent_version=6,
        trial_id="exp-20260516T201030Z-0042",
        issued_at_seq=247,
        issued_by="fast_llm",
        reason="peer narration: rotate j5 -12 deg",
        diff={"horizon_s": {"from": 3.0, "to": 1.5}},
        applied=True,
    )


def sample_trial_spec() -> TrialSpec:
    """Return a sample TrialSpec."""
    return TrialSpec(
        trial_id="exp-20260516T201030Z-0042",
        skill="pick_socks",
        skill_version="0a1b2c3",
        conditions={"object_pose": [0.30, -0.10, 0.05, 0.0, 0.0, 0.0]},
        timeout_s=45,
        success_criteria_ref="skills/pick_socks/success_criteria.py:succeeded",
    )


def sample_trial_result() -> TrialResult:
    """Return a sample TrialResult."""
    return TrialResult(
        trial_id="exp-20260516T201030Z-0042",
        outcome="success",
        duration_s=27.4,
        metrics={"min_clearance_m": 0.12, "max_force_n": 8.4},
        episode_path="innate-os/skills/pick_socks/episodes/exp-…/0042.h5",
        replan_count=3,
    )


def sample_experiment_plan() -> ExperimentPlan:
    """Return a sample ExperimentPlan with one trial."""
    exp_id = new_exp_id()
    return ExperimentPlan(
        exp_id=exp_id,
        skill="pick_socks",
        baseline_skill_version="0a1b2c3",
        intent="improve recovery from initial mis-grasp",
        trials=[sample_trial_spec()],
        mix=ExperimentMix(),
        success_threshold=0.6,
        n_eval_trials=20,
        branch=f"skill/pick_socks/{exp_id}",
        claude_model="claude-opus-4-7",
        issued_at="2026-05-16T20:10:30Z",
    )


def sample_episode() -> Episode:
    """Return a sample Episode pointer."""
    return Episode(
        trial_id="exp-20260516T201030Z-0042",
        exp_id="exp-20260516T201030Z",
        skill="pick_socks",
        skill_version="0a1b2c3",
        outcome="success",
        conditions={"lighting": "ambient"},
        episode_path="innate-os/skills/pick_socks/episodes/exp-…/0042.h5",
        n_steps=274,
    )


def sample_log_entry() -> LogEntry:
    """Return a sample LogEntry."""
    return LogEntry(
        ts="2026-05-16T20:11:03.421Z",
        level="info",
        comp="trial_runner",
        exp_id="exp-20260516T201030Z",
        trial_id="exp-20260516T201030Z-0042",
        event="trial.success",
        data={"duration_s": 27.4},
    )


def sample_narration_event() -> NarrationEvent:
    """Return a sample NarrationEvent."""
    return NarrationEvent(
        id=new_ulid(),
        src="maurice-02",
        dst="maurice-01",
        ts=1715890245.123,
        valid_until_seq=250,
        urgency="correct",
        confidence=0.82,
        narration="rotate wrist negative 12 degrees",
        corrections=NarrationCorrections(
            ee_translation_m=[0.05, 0.0, -0.03],
            ee_rotation_rpy=[0.0, 0.0, -0.21],
            joint_deltas_rad={"j5": -0.21},
            warnings=["near_joint_limit:j2"],
            abort=False,
        ),
        references=[
            NarrationReference(kind="trial", id="exp-…/0023", reason="same wrist drift"),
        ],
        trace=NarrationTrace(
            watcher_obs_seq=12047,
            vlm_model="innate_vlm@v3",
            frame_path="/tmp/harness-shm/exp-…/watch_0042/cam_2/0247.jpg",
        ),
    )


def sample_narration_corrections() -> NarrationCorrections:
    """Return a sample NarrationCorrections."""
    return NarrationCorrections(
        ee_translation_m=[0.05, 0.0, -0.03],
        joint_deltas_rad={"j5": -0.12},
        warnings=["cord_wrap_540deg"],
        abort=False,
    )


def sample_interrupt() -> Interrupt:
    """Return a sample Interrupt at level SAFETY."""
    return Interrupt(
        id=new_interrupt_id(),
        level=InterruptLevel.SAFETY,
        source="safety_envelope",
        cause="self_collision_capsule_j5_torso",
        cause_hash="sha1:abcdef",
        state={"trial_id": "exp-…/0042", "seq": 247, "phase": "approach"},
        exit_mode="R",
        decel_profile="smooth_50ms",
        recovery={"kind": "retreat", "target": "last_safe_pose", "est_ms": 1200},
    )


def sample_skill_requires() -> SkillRequires:
    """Return a sample SkillRequires."""
    return SkillRequires(peer="solo", uses=["vlm", "fast_llm"])


def sample_perception() -> Perception:
    """Return a sample Perception."""
    return Perception(fields={"obj_pose": [0.3, -0.1, 0.05], "ee_z": 0.4})


def sample_attempt_plan() -> AttemptPlan:
    """Return a sample AttemptPlan."""
    return AttemptPlan(
        strategy="top_down",
        target=[0.31, -0.11, 0.05],
        approach_height=0.10,
        speed=0.5,
        extras={"pre_grasp_width": 0.05},
    )


def sample_attempt_outcome() -> AttemptOutcome:
    """Return a sample AttemptOutcome."""
    return AttemptOutcome(
        attempt=4,
        outcome="failure",
        reason="empty_close",
        strategy="side_pinch",
        plan=sample_attempt_plan(),
        perturbation={"xy": [0.008, -0.012], "yaw": 0.02},
        duration_s=18.4,
        ticks=184,
        fast_llm_residuals=12,
        peer_narrations_consumed=0,
        trajectory_hash="sha1:beadbeef",
    )


def sample_outcome() -> Outcome:
    """Return a sample Outcome."""
    return Outcome(kind="success", plan=sample_attempt_plan(), reason=None)


def sample_retry_decision() -> RetryDecision:
    """Return a sample RetryDecision."""
    return RetryDecision(retry=True, strategy="top_down", perturbation_scale=1.5)


def sample_retry_policy() -> RetryPolicy:
    """Return a sample RetryPolicy with defaults."""
    return RetryPolicy()


def sample_safety_verdict() -> SafetyVerdict:
    """Return a sample SafetyVerdict."""
    return SafetyVerdict(verdict="ok", reason=None)


def sample_cord_state() -> CordState:
    """Return a sample CordState."""
    return CordState(state="ok", wrap_rad=0.0, base_yaw_rad=0.0, last_reset_t=None)
