"""Round-trip every Spine schema via model_dump_json + model_validate_json."""

from __future__ import annotations

from typing import Any

import pytest

from harness_control import testing
from harness_control.schemas import (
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


_CASES: list[tuple[Any, Any]] = [
    (Proprio, testing.sample_proprio),
    (ImageRef, testing.sample_image_ref),
    (ObservationFrame, testing.sample_observation_frame),
    (Action, testing.sample_action),
    (ChunkTarget, testing.sample_chunk_target),
    (ActionChunk, testing.sample_action_chunk),
    (Plan, testing.sample_plan),
    (PlanVersion, testing.sample_plan_version),
    (TrialSpec, testing.sample_trial_spec),
    (TrialResult, testing.sample_trial_result),
    (ExperimentMix, lambda: ExperimentMix()),
    (ExperimentPlan, testing.sample_experiment_plan),
    (Episode, testing.sample_episode),
    (LogEntry, testing.sample_log_entry),
    (NarrationCorrections, testing.sample_narration_corrections),
    (NarrationEvent, testing.sample_narration_event),
    (Interrupt, testing.sample_interrupt),
    (SkillRequires, testing.sample_skill_requires),
    (Perception, testing.sample_perception),
    (AttemptPlan, testing.sample_attempt_plan),
    (AttemptOutcome, testing.sample_attempt_outcome),
    (Outcome, testing.sample_outcome),
    (RetryDecision, testing.sample_retry_decision),
    (RetryPolicy, testing.sample_retry_policy),
    (SafetyVerdict, testing.sample_safety_verdict),
    (CordState, testing.sample_cord_state),
]


@pytest.mark.parametrize("model_cls,factory", _CASES, ids=[c[0].__name__ for c in _CASES])
def test_round_trip(model_cls: Any, factory: Any) -> None:
    """Every model: build via factory, dump JSON, parse JSON, assert structural equality."""
    obj = factory()
    assert isinstance(obj, model_cls)
    blob = obj.model_dump_json()
    assert isinstance(blob, str) and len(blob) > 0
    restored = model_cls.model_validate_json(blob)
    assert restored == obj


def test_interrupt_level_int_enum() -> None:
    """InterruptLevel members compare numerically and have the expected ordering."""
    assert InterruptLevel.HARDWARE == 0
    assert InterruptLevel.SAFETY < InterruptLevel.USER_DIRECTIVE
    assert int(InterruptLevel.PLAN_AMENDMENT) == 9


def test_outcome_literal_rejects_garbage() -> None:
    """OutcomeKind Literal validator rejects unknown values."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TrialResult(
            trial_id="t-1",
            outcome="nope-not-a-real-outcome",  # type: ignore[arg-type]
            duration_s=1.0,
        )
