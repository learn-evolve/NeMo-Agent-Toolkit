"""harness_control — the Spine package for the learning-harness.

Re-exports the canonical schemas, contracts (Protocols), channel constants,
config helpers, ULID helpers, error hierarchy, and CLI dispatch.

See `~/.learning-harness/planning.md` §24.1 for the contract.
"""

from __future__ import annotations

from . import channels, contracts, schemas
from .bus_iface import Bus
from .cli import dispatch, register, registered
from .config import Settings, reset_settings_cache, settings
from .errors import (
    BusError,
    ConfigError,
    HarnessError,
    InterruptError,
    IPCError,
    LLMError,
    PlanError,
    SafetyError,
    SchemaError,
    ShmError,
)
from .ids import (
    bot_display_name,
    bot_id,
    new_exp_id,
    new_interrupt_id,
    new_trial_id,
    new_ulid,
    peer_bot_ids,
)
from .schemas import (
    Action, ActionChunk, AttemptOutcome, AttemptPlan, ChunkTarget, CordState,
    Episode, ExperimentMix, ExperimentPlan, ImageRef, Interrupt, InterruptLevel,
    LogEntry, NarrationCorrections, NarrationEvent, NarrationReference,
    NarrationTrace, ObservationFrame, Outcome, Perception, Plan, PlanVersion,
    Proprio, RetryDecision, RetryPolicy, SafetyVerdict, SkillRequires,
    TrialResult, TrialSpec,
)
from .shm_iface import Shm

__all__ = [
    "channels", "contracts", "schemas", "Bus", "Shm",
    "Settings", "settings", "reset_settings_cache",
    "dispatch", "register", "registered",
    "new_ulid", "new_exp_id", "new_trial_id", "new_interrupt_id",
    "bot_id", "bot_display_name", "peer_bot_ids",
    "HarnessError", "SchemaError", "BusError", "ShmError", "SafetyError",
    "ConfigError", "IPCError", "LLMError", "PlanError", "InterruptError",
    "Action", "ActionChunk", "AttemptOutcome", "AttemptPlan", "ChunkTarget",
    "CordState", "Episode", "ExperimentMix", "ExperimentPlan", "ImageRef",
    "Interrupt", "InterruptLevel", "LogEntry", "NarrationCorrections",
    "NarrationEvent", "NarrationReference", "NarrationTrace",
    "ObservationFrame", "Outcome", "Perception", "Plan", "PlanVersion",
    "Proprio", "RetryDecision", "RetryPolicy", "SafetyVerdict",
    "SkillRequires", "TrialResult", "TrialSpec",
]
