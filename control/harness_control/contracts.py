"""ABCs for every harness component. Implemented downstream; never instantiated here.

All ABCs use typing.Protocol. Where structural-isinstance checks are sensible
(no `__init__` quirks, methods only), the protocol is marked @runtime_checkable.
"""

from __future__ import annotations

from typing import Any, Iterator, Protocol, runtime_checkable

from .schemas import (
    Action,
    ActionChunk,
    AttemptOutcome,
    AttemptPlan,
    CordState,
    Episode,
    ExperimentPlan,
    Interrupt,
    InterruptLevel,
    LogEntry,
    NarrationEvent,
    ObservationFrame,
    Perception,
    Plan,
    PlanVersion,
    RetryDecision,
    SafetyVerdict,
    SkillRequires,
    TrialResult,
    TrialSpec,
)


# ---------------------------------------------------------------------------
# Transport (§5, §16)
# ---------------------------------------------------------------------------


@runtime_checkable
class Bus(Protocol):
    """Local pub/sub transport (Redis in prod, InMemoryBus in tests)."""

    def publish(self, channel: str, payload: dict[str, Any]) -> int:
        """Publish a JSON-serializable payload to `channel`; return delivery count."""

    def psubscribe(self, pattern: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield (channel, payload) pairs for every message matching the glob `pattern`."""

    def get(self, key: str) -> dict[str, Any] | None:
        """Return the stored JSON value at `key`, or None."""

    def set(self, key: str, value: dict[str, Any], ttl_s: float | None = None) -> None:
        """Store `value` at `key`; optionally expire after `ttl_s` seconds."""

    def lock_ttl(self, key: str, seconds: float) -> bool:
        """Acquire a TTL'd lock at `key`; return True iff acquired."""

    def close(self) -> None:
        """Release every resource held by the bus."""


@runtime_checkable
class Shm(Protocol):
    """Tmpfs image-by-path store (§5.2 bytes-never-on-redis)."""

    def write_jpeg(self, path_parts: list[str], data: bytes) -> str:
        """Write `data` to a path under shm root joined from `path_parts`; return abs path."""

    def read_jpeg(self, path: str) -> bytes:
        """Return the bytes of the JPEG at `path`."""

    def gc(self, older_than_s: float) -> int:
        """Reap shm entries older than `older_than_s` seconds; return count removed."""

    def close(self) -> None:
        """Release every resource held by the shm store."""


@runtime_checkable
class IPCTransport(Protocol):
    """File-IPC (Maildir-style) for talking to Claude / Codex (§F)."""

    def send(self, inbox: str, message: dict[str, Any]) -> str:
        """Write `message` to the named inbox; return the message id."""

    def poll(self, outbox: str) -> list[dict[str, Any]]:
        """Drain the named outbox; return every pending message."""

    def archive(self, message_id: str) -> None:
        """Move a processed message to the archive."""


@runtime_checkable
class SwarmTransport(Protocol):
    """Cross-bot transport (MQTT in prod) — mirrors selected local channels."""

    def publish(self, topic: str, payload: dict[str, Any], qos: int = 1) -> None:
        """Publish to an MQTT topic with the given QoS."""

    def subscribe(self, topic: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield (topic, payload) pairs for every message matching `topic`."""

    def close(self) -> None:
        """Release every resource held by the swarm transport."""


# ---------------------------------------------------------------------------
# Robot I/O
# ---------------------------------------------------------------------------


class Sensor(Protocol):
    """Anything that produces ObservationFrames."""

    def latest(self) -> ObservationFrame | None:
        """Return the most recent observation, or None if not ready."""

    def start(self) -> None:
        """Begin publishing observations."""

    def stop(self) -> None:
        """Stop publishing observations."""


class Robot(Protocol):
    """Anything that consumes Actions and reports outcome."""

    def send(self, action: Action) -> None:
        """Execute `action` on the robot (or its simulator)."""

    def home(self) -> None:
        """Move to a known safe home pose."""

    def emergency_stop(self) -> None:
        """Force an immediate level-0 stop (Mode H)."""


# ---------------------------------------------------------------------------
# Planning / executing
# ---------------------------------------------------------------------------


class Planner(Protocol):
    """Pre-trial planner (Claude in prod, deterministic stub for offline tests)."""

    def propose(self, skill: str, intent: str) -> ExperimentPlan:
        """Return a fresh ExperimentPlan for `skill`."""


class Executor(Protocol):
    """The fast-loop executor: residual on top of the skill's plan."""

    def tick(self, obs: ObservationFrame, plan: Plan) -> Action | ActionChunk:
        """One reflexive/tactical tick."""


class Skill(Protocol):
    """A closed-loop skill (§38.1)."""

    name: str
    requires: SkillRequires
    sub_strategies: list[str]

    def perceive(self, obs: ObservationFrame) -> Perception:
        """Extract features from `obs` for plan/success/failure checks."""

    def plan(self, perc: Perception, attempt: int, strategy: str) -> AttemptPlan:
        """Produce a deterministic per-attempt plan."""

    def act(self, plan: AttemptPlan, obs: ObservationFrame) -> Action | None:
        """Return the next action target, or None when the attempt completes."""

    def success(self, obs: ObservationFrame, perc: Perception) -> bool:
        """Return True when the success predicate fires."""

    def failure(self, obs: ObservationFrame, perc: Perception) -> str | None:
        """Return a reason string if the attempt should fail, else None."""

    def on_attempt_end(self, outcome: AttemptOutcome) -> RetryDecision:
        """Decide whether (and how) to retry after one attempt finishes."""


# ---------------------------------------------------------------------------
# Persistence / logging
# ---------------------------------------------------------------------------


class EpisodeWriter(Protocol):
    """Writes the canonical innate-os HDF5 plus sidecars."""

    def open(self, trial_id: str) -> None:
        """Open writers for a new trial."""

    def append(self, obs: ObservationFrame, action: Action) -> None:
        """Append one tick to the in-progress episode."""

    def close(self, result: TrialResult) -> Episode:
        """Finalize the episode and return its file-ref."""


class LogSink(Protocol):
    """One sink the logging tee writes to (W&B, HF, jsonl, etc.)."""

    def emit(self, entry: LogEntry) -> None:
        """Persist one LogEntry; never raise from a transient backend failure."""

    def flush(self) -> None:
        """Force any buffered entries to their backend."""

    def close(self) -> None:
        """Release every resource held by the sink."""


# ---------------------------------------------------------------------------
# Safety / interrupts (§35)
# ---------------------------------------------------------------------------


class SafetyChecker(Protocol):
    """Safety envelope: predicts collisions, joint-limit/ground violations, etc."""

    def check(self, action: Action, cord: CordState | None = None) -> SafetyVerdict:
        """Return a SafetyVerdict for `action` given current state."""


@runtime_checkable
class InterruptDispatcher(Protocol):
    """In-process interrupt priority queue + dispatcher (§35)."""

    def fire(self, interrupt: Interrupt) -> None:
        """Enqueue an interrupt; higher levels preempt lower ones."""

    def subscribe(self, level_min: InterruptLevel, callback: Any) -> None:
        """Register a callback for every interrupt at `level_min` or higher."""

    def current(self) -> Interrupt | None:
        """Return the currently-active interrupt, if any."""


# ---------------------------------------------------------------------------
# Voice (§E)
# ---------------------------------------------------------------------------


class VoiceTTS(Protocol):
    """Text-to-speech engine wrapper."""

    def say(self, text: str, priority: int = 0) -> None:
        """Speak `text`. Higher priorities preempt the current utterance."""

    def silence(self) -> None:
        """Drop every queued utterance immediately."""


class VoiceSTT(Protocol):
    """Speech-to-text engine wrapper."""

    def listen(self) -> Iterator[str]:
        """Yield recognized phrases."""

    def stop(self) -> None:
        """Stop the listener."""


class FeedbackDaemon(Protocol):
    """Claude feedback daemon (§E)."""

    def tick(self) -> None:
        """Run one polling iteration (read trials, call Claude, write notes)."""


# ---------------------------------------------------------------------------
# Swarm coordination (§16)
# ---------------------------------------------------------------------------


class RoleAgent(Protocol):
    """Per-bot role state machine (worker | watcher | idle)."""

    def role(self) -> str:
        """Return the current role string."""

    def yield_role(self) -> None:
        """Hand the worker role to the peer at the next trial boundary."""


class WatcherAgent(Protocol):
    """Watcher-side narration agent (§25)."""

    def narrate(self, peer_obs: dict[str, Any]) -> NarrationEvent:
        """Return the next NarrationEvent for the peer."""


# ---------------------------------------------------------------------------
# LLM / plans
# ---------------------------------------------------------------------------


class LocalLLM(Protocol):
    """The Ollama-shaped local LLM client used by the fast executor."""

    def complete(self, prompt: str, *, num_predict: int = 128, temperature: float = 0.4) -> str:
        """Return a completion string. Late or invalid completions raise LLMError."""


class PlanManager(Protocol):
    """In-process plan amendment validator (§28.2)."""

    def current(self, trial_id: str) -> PlanVersion | None:
        """Return the active PlanVersion for a trial, if any."""

    def amend(self, proposal: PlanVersion) -> PlanVersion:
        """Validate + accept (or reject) a proposed amendment; return the recorded version."""
