"""FastExecutor: the 10 Hz tactical loop (planning §26, §27.2, §37.4).

Each tick: read obs → render prompt → call LocalLLM (one outstanding, §37.4)
→ parse ActionChunk → publish on ACT_CHUNK/ACT_CMD. Honors HARNESS_LLM_*
soft/hard budgets. Parse failure → fallback chunk + `llm.invalid` log.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import time as _time
from dataclasses import dataclass
from typing import Any, Protocol

from harness_control.channels import (
    ACT_CHUNK,
    ACT_CMD,
    EVT_LOG,
    SWARM_NARRATION_NUMERIC,
)
from harness_control.errors import LLMError
from harness_control.ids import new_ulid
from harness_control.llm_local import LocalLLM
from harness_control.prompts import worker_v1 as _worker_v1
from harness_control.schemas import (
    Action,
    ActionChunk,
    ChunkTarget,
    NarrationEvent,
    ObservationFrame,
    Plan,
)

_VALID_KINDS = {"joint", "cartesian", "twist", "primitive", "safety_retreat"}


class _Clock(Protocol):
    """Minimal clock surface used by the executor."""

    def now(self) -> float: ...


class _RealClock:
    """`time.monotonic`-backed clock."""

    def now(self) -> float:
        """Return monotonic seconds."""
        return _time.monotonic()


def _env_int(name: str, default: int) -> int:
    """Read an int env var; fall back to `default` on any parse failure."""
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _now_iso() -> str:
    """Return a UTC ISO-8601 timestamp with millisecond precision."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _coerce(model_cls: Any, payload: dict[str, Any]) -> Any | None:
    """Validate a pydantic model from a bus payload; return None on failure."""
    try:
        return model_cls.model_validate(payload)
    except Exception:
        return None


@dataclass
class _ParseResult:
    """Outcome of parsing an LLM response body."""

    ok: bool
    chunk: ActionChunk | None = None
    reason: str | None = None


def _parse_llm_body(
    body: str,
    *,
    trial_id: str,
    plan_id: str,
    plan_version: int,
    issued_at_seq: int,
    horizon_ms: int,
) -> _ParseResult:
    """Parse an LLM JSON body into an ActionChunk (single-action or chunk variant)."""
    try:
        obj = json.loads(body)
    except Exception as exc:
        return _ParseResult(ok=False, reason=f"json: {exc}")
    if not isinstance(obj, dict):
        return _ParseResult(ok=False, reason="not a JSON object")

    kind = obj.get("kind")

    # Chunk variant (§26.2): kind == "<inner>_chunk"
    if isinstance(kind, str) and kind.endswith("_chunk"):
        inner = kind[: -len("_chunk")] or "joint"
        if inner not in _VALID_KINDS:
            return _ParseResult(ok=False, reason=f"unknown inner kind: {inner}")
        raw = obj.get("chunks") or obj.get("targets") or []
        if not isinstance(raw, list) or not raw:
            return _ParseResult(ok=False, reason="empty chunks")
        hs = obj.get("horizon_s")
        chunk_horizon = int(hs * 1000) if isinstance(hs, (int, float)) and hs > 0 else horizon_ms
        step = max(1, chunk_horizon // max(1, len(raw)))
        targets: list[ChunkTarget] = []
        for i, entry in enumerate(raw):
            if isinstance(entry, list):
                vec, dt = [float(v) for v in entry], step * (i + 1)
            elif isinstance(entry, dict):
                vec = [float(v) for v in (entry.get("vec") or [])]
                dt = int(entry.get("dt_ms") or entry.get("t_offset_ms") or step * (i + 1))
            else:
                return _ParseResult(ok=False, reason="bad chunk entry")
            try:
                targets.append(ChunkTarget(dt_ms=dt, kind=inner, vec=vec))
            except Exception as exc:
                return _ParseResult(ok=False, reason=f"chunk-target invalid: {exc}")
        try:
            chunk = ActionChunk(
                chunk_id=new_ulid(),
                trial_id=trial_id,
                plan_id=plan_id,
                plan_version=plan_version,
                issued_at_seq=issued_at_seq,
                horizon_ms=chunk_horizon,
                targets=targets,
                source="fast_llm",
            )
        except Exception as exc:
            return _ParseResult(ok=False, reason=f"chunk invalid: {exc}")
        return _ParseResult(ok=True, chunk=chunk)

    # Single-action variant
    if kind not in _VALID_KINDS:
        return _ParseResult(ok=False, reason=f"unknown kind: {kind}")
    vec_raw = obj.get("vec") or []
    if not isinstance(vec_raw, list):
        return _ParseResult(ok=False, reason="vec not a list")
    try:
        vec = [float(v) for v in vec_raw]
    except (TypeError, ValueError) as exc:
        return _ParseResult(ok=False, reason=f"vec not numeric: {exc}")
    try:
        chunk = ActionChunk(
            chunk_id=new_ulid(),
            trial_id=trial_id,
            plan_id=plan_id,
            plan_version=plan_version,
            issued_at_seq=issued_at_seq,
            horizon_ms=horizon_ms,
            targets=[ChunkTarget(dt_ms=horizon_ms, kind=kind, vec=vec)],
            source="fast_llm",
        )
    except Exception as exc:
        return _ParseResult(ok=False, reason=f"single-action invalid: {exc}")
    return _ParseResult(ok=True, chunk=chunk)


class _InFlightCall:
    """Bookkeeping for one async LLM call (one-call-in-flight, §37.4)."""

    __slots__ = ("thread", "cancel_event", "result", "error", "started_at", "obs_seq")

    def __init__(self, started_at: float, obs_seq: int) -> None:
        """Initialize an empty in-flight record."""
        self.thread: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.result: str | None = None
        self.error: Exception | None = None
        self.started_at = started_at
        self.obs_seq = obs_seq

    def alive(self) -> bool:
        """Return True while the worker thread is still running."""
        t = self.thread
        return t is not None and t.is_alive()


def _identity_chunk(plan: Plan, obs: ObservationFrame, horizon_ms: int) -> ActionChunk:
    """Build a single-target chunk that emits `plan.next` (or current qpos) unchanged."""
    next_wp = plan.waypoints[0] if plan.waypoints else list(obs.proprio.qpos)
    return ActionChunk(
        chunk_id=new_ulid(),
        trial_id=plan.trial_id or obs.trial_id,
        plan_id=new_ulid(),
        plan_version=1,
        issued_at_seq=obs.seq,
        horizon_ms=horizon_ms,
        targets=[ChunkTarget(dt_ms=horizon_ms, kind="joint", vec=list(next_wp))],
        source="skill",
    )


class FastExecutor:
    """10 Hz residual executor (planning §26.1 + §27.2 + §37.4)."""

    def __init__(
        self,
        *,
        bus: Any,
        llm: LocalLLM,
        plan: Plan,
        skill: str = "unknown",
        skill_version: str = "0.0.0",
        bot_id: str = "maurice-01",
        clock: _Clock | None = None,
        fast_loop_hz: float = 10.0,
        chunk_horizon_ms: int = 500,
        history_max: int = 3,
        grammar: str | None = "json",
    ) -> None:
        """Wire dependencies. Budgets come from HARNESS_LLM_* env vars."""
        if fast_loop_hz <= 0:
            raise ValueError("fast_loop_hz must be > 0")
        self._bus = bus
        self._llm = llm
        self._plan = plan
        self._skill = skill
        self._skill_version = skill_version
        self._bot_id = bot_id
        self._clock: _Clock = clock or _RealClock()
        self._chunk_horizon_ms = int(chunk_horizon_ms)
        self._history_max = int(history_max)
        self._grammar = grammar
        self._soft_ms = _env_int("HARNESS_LLM_SOFT_BUDGET_MS", 60)
        self._hard_ms = max(self._soft_ms, _env_int("HARNESS_LLM_HARD_BUDGET_MS", 200))
        self._inflight: _InFlightCall | None = None
        self._history: list[Action] = []
        self._last_chunk: ActionChunk | None = None
        self._last_peer: NarrationEvent | None = None
        self._tick_count = 0
        self._narr_iter = self._safe_psubscribe(SWARM_NARRATION_NUMERIC)

    def set_plan(self, plan: Plan) -> None:
        """Swap in a new Plan at trial boundaries (not mid-tick)."""
        self._plan = plan

    def tick(self, obs: ObservationFrame, plan: Plan) -> ActionChunk:
        """One synchronous tick: render → call LLM → publish ActionChunk."""
        self._plan = plan
        self._drain_narration()
        chunk = self._do_tick(obs)
        self._tick_count += 1
        return chunk

    # -- internals -----------------------------------------------------------

    def _safe_psubscribe(self, pattern: str) -> Any:
        """Best-effort psubscribe; returns None if the bus lacks one."""
        psub = getattr(self._bus, "psubscribe", None)
        if psub is None:
            return None
        try:
            return psub(pattern)
        except Exception:
            return None

    def _drain_narration(self) -> None:
        """Pull pending peer narrations; keep the freshest one."""
        if self._narr_iter is None:
            return
        for _ch, payload in self._narr_iter:
            narr = _coerce(NarrationEvent, payload)
            if narr is not None:
                self._last_peer = narr

    def _start_llm_call(self, prompt: str, obs_seq: int) -> _InFlightCall:
        """Spawn a worker thread for the LLM call (one outstanding — §37.4)."""
        call = _InFlightCall(started_at=self._clock.now(), obs_seq=obs_seq)

        def _worker() -> None:
            try:
                call.result = self._llm.call(
                    prompt,
                    num_predict=128,
                    temperature=0.4,
                    grammar=self._grammar,
                    cancel_event=call.cancel_event,
                    timeout_s=max(0.1, self._hard_ms / 1000.0),
                )
            except Exception as exc:
                call.error = exc

        call.thread = threading.Thread(target=_worker, daemon=True, name="fast-llm-call")
        call.thread.start()
        return call

    def _await_with_budgets(self, call: _InFlightCall) -> tuple[str | None, str]:
        """Wait for `call` honoring soft/hard budgets. Return (body, tag)."""
        thread = call.thread
        if thread is None:
            return None, "error"
        thread.join(timeout=self._hard_ms / 1000.0)
        elapsed_ms = (self._clock.now() - call.started_at) * 1000.0
        if thread.is_alive():
            call.cancel_event.set()
            thread.join(timeout=0.05)
            return None, "hard_late"
        if call.error is not None:
            msg = str(call.error).lower()
            if isinstance(call.error, LLMError) and "cancel" in msg:
                return None, "cancelled"
            return None, "error"
        if elapsed_ms <= self._soft_ms:
            return call.result, "ok"
        return call.result, "soft_late"

    def _do_tick(self, obs: ObservationFrame) -> ActionChunk:
        """Inner tick body — see class docstring for sequence."""
        plan = self._plan
        prev = self._inflight
        if prev is not None and prev.alive():
            prev.cancel_event.set()
            self._publish_log(
                "llm.cancelled",
                {"prev_obs_seq": prev.obs_seq, "new_obs_seq": obs.seq},
            )

        prompt = _worker_v1.render(
            skill=self._skill,
            skill_version=self._skill_version,
            plan=plan,
            obs=obs,
            peer=self._last_peer,
            history=self._history,
            bot_id=self._bot_id,
        )
        call = self._start_llm_call(prompt, obs.seq)
        self._inflight = call
        body, tag = self._await_with_budgets(call)

        if tag == "ok":
            self._publish_log("llm.call", {"obs_seq": obs.seq, "tag": tag})
        elif tag in ("soft_late", "hard_late"):
            self._publish_log(
                "llm.late",
                {"obs_seq": obs.seq, "tag": tag,
                 "soft_ms": self._soft_ms, "hard_ms": self._hard_ms},
            )
        else:
            self._publish_log("llm.error", {"obs_seq": obs.seq, "tag": tag})

        if body is None:
            chunk = self._fallback_chunk(plan, obs)
        else:
            plan_id = self._last_chunk.plan_id if self._last_chunk else new_ulid()
            plan_version = self._last_chunk.plan_version if self._last_chunk else 1
            parsed = _parse_llm_body(
                body,
                trial_id=plan.trial_id or obs.trial_id,
                plan_id=plan_id,
                plan_version=plan_version,
                issued_at_seq=obs.seq,
                horizon_ms=self._chunk_horizon_ms,
            )
            if parsed.ok and parsed.chunk is not None:
                chunk = parsed.chunk
            else:
                self._publish_log(
                    "llm.invalid",
                    {"obs_seq": obs.seq, "reason": parsed.reason},
                )
                chunk = self._fallback_chunk(plan, obs)

        self._publish_chunk(chunk)
        self._record_history(chunk)
        self._last_chunk = chunk
        return chunk

    def _fallback_chunk(self, plan: Plan, obs: ObservationFrame) -> ActionChunk:
        """Replay the prior chunk's targets or emit `plan.next` unchanged."""
        if self._last_chunk is not None:
            prev = self._last_chunk
            return ActionChunk(
                chunk_id=new_ulid(),
                trial_id=prev.trial_id,
                plan_id=prev.plan_id,
                plan_version=prev.plan_version,
                issued_at_seq=obs.seq,
                horizon_ms=prev.horizon_ms,
                targets=list(prev.targets),
                source="skill",
            )
        return _identity_chunk(plan, obs, self._chunk_horizon_ms)

    def _publish_chunk(self, chunk: ActionChunk) -> None:
        """Publish on ACT_CHUNK and a flattened Action on ACT_CMD."""
        try:
            self._bus.publish(ACT_CHUNK, chunk.model_dump())
        except Exception as exc:
            self._publish_log("bus.publish_failed", {"channel": ACT_CHUNK, "err": str(exc)})
            return
        if not chunk.targets:
            return
        t0 = chunk.targets[0]
        action = Action(
            trial_id=chunk.trial_id,
            seq=chunk.issued_at_seq,
            kind=t0.kind,
            vec=list(t0.vec),
            ttl_ms=int(t0.dt_ms or chunk.horizon_ms),
            source=chunk.source,
        )
        try:
            self._bus.publish(ACT_CMD, action.model_dump())
        except Exception as exc:
            self._publish_log("bus.publish_failed", {"channel": ACT_CMD, "err": str(exc)})

    def _record_history(self, chunk: ActionChunk) -> None:
        """Append the chunk's first target onto the bounded history ring."""
        if not chunk.targets:
            return
        t0 = chunk.targets[0]
        self._history.append(Action(
            trial_id=chunk.trial_id,
            seq=chunk.issued_at_seq,
            kind=t0.kind,
            vec=list(t0.vec),
            ttl_ms=int(t0.dt_ms or chunk.horizon_ms),
            source=chunk.source,
        ))
        if len(self._history) > self._history_max:
            self._history = self._history[-self._history_max :]

    def _publish_log(self, event: str, data: dict[str, Any]) -> None:
        """Publish a structured LogEntry payload onto EVT_LOG."""
        entry = {
            "ts": _now_iso(),
            "level": "info",
            "comp": "fast_executor",
            "exp_id": None,
            "trial_id": self._plan.trial_id if self._plan else None,
            "event": event,
            "data": data,
        }
        try:
            self._bus.publish(EVT_LOG, entry)
        except Exception:  # pragma: no cover
            pass


__all__ = ["FastExecutor"]
