"""Thin trial-runner shell (planning §38.3).

Owns: setup, attempt loop, retry-with-retreat + perturbation, ctl.trial.* bus
events, all sidecar writes (§31.1), and the canonical episode.h5 (§8.6).
Retry policy = HARNESS_SKILL_* env defaults overridden by skill metadata.
"""

from __future__ import annotations

import os
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Union

from harness_control.episode_writer import H5EpisodeWriter
from harness_control.sidecar_writers import TrialSidecars

try:
    from harness_control.channels import (
        CTL_TRIAL_START, CTL_TRIAL_GO, CTL_TRIAL_STOP, CTL_TRIAL_RESULT, ACT_CMD,
    )
except Exception:  # pragma: no cover
    CTL_TRIAL_START, CTL_TRIAL_GO = "ctl.trial.start", "ctl.trial.go"
    CTL_TRIAL_STOP, CTL_TRIAL_RESULT, ACT_CMD = "ctl.trial.stop", "ctl.trial.result", "act.cmd"

try:
    from harness_control.errors import HarnessError  # noqa: F401
except Exception:  # pragma: no cover
    class HarnessError(RuntimeError):
        """Fallback HarnessError used when Spine isn't installed yet."""

try:
    from harness_control.ids import new_trial_id
except Exception:  # pragma: no cover
    def new_trial_id(prefix: str = "trial") -> str:
        """Fallback trial-id minter used when Spine isn't installed yet."""
        return f"{prefix}-{int(time.time() * 1000)}"


def _env(name: str, default: float, cast=float) -> Any:
    """Read env var as cast(default) tolerating empty / unparseable values."""
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return cast(raw)
    except (TypeError, ValueError):
        return default


@dataclass
class _RetryPolicy:
    """Resolved retry policy (env defaults, then skill metadata overrides)."""

    max_attempts: int = 20
    attempt_timeout_s: float = 30.0
    trial_timeout_s: float = 180.0
    perturb_xy_m: float = 0.02
    perturb_yaw_rad: float = 0.10
    retreat_m: float = 0.10
    llm_hint_after: int = 5

    @classmethod
    def from_env(cls) -> "_RetryPolicy":
        """Build defaults from HARNESS_SKILL_* / HARNESS_RETRY_* env vars."""
        return cls(
            max_attempts=int(_env("HARNESS_SKILL_MAX_ATTEMPTS", 20, int)),
            attempt_timeout_s=_env("HARNESS_SKILL_ATTEMPT_TIMEOUT_S", 30.0),
            trial_timeout_s=_env("HARNESS_SKILL_TRIAL_TIMEOUT_S", 180.0),
            perturb_xy_m=_env("HARNESS_RETRY_PERTURB_XY_M", 0.02),
            perturb_yaw_rad=_env("HARNESS_RETRY_PERTURB_YAW_RAD", 0.10),
            retreat_m=_env("HARNESS_RETRY_RETREAT_M", 0.10),
            llm_hint_after=int(_env("HARNESS_LLM_HINT_AFTER_FAILS", 5, int)),
        )

    def merge_skill(self, meta: dict[str, Any]) -> "_RetryPolicy":
        """Apply meta['retry_policy'] overrides on top of `self`."""
        rp = (meta or {}).get("retry_policy") if isinstance(meta, dict) else None
        if not isinstance(rp, dict):
            return self
        out = _RetryPolicy(**self.__dict__)
        mapping = {
            "max_total_attempts": ("max_attempts", int),
            "attempt_timeout_s": ("attempt_timeout_s", float),
            "trial_timeout_s": ("trial_timeout_s", float),
            "perturb_xy_m": ("perturb_xy_m", float),
            "perturb_yaw_rad": ("perturb_yaw_rad", float),
            "retreat_m": ("retreat_m", float),
            "llm_hint_after": ("llm_hint_after", int),
        }
        for k, (attr, cast) in mapping.items():
            if k in rp:
                setattr(out, attr, cast(rp[k]))
        return out


@dataclass
class _AttemptOutcome:
    """Per-attempt result captured by `_run_attempt` (§38.8)."""

    attempt: int
    success: bool
    reason: Optional[str]
    strategy: str
    duration_s: float
    ticks: int


def _coerce_dict(obj: Any) -> dict[str, Any]:
    """Best-effort dict view of a pydantic model / dataclass / dict."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    for attr in ("model_dump", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    try:
        return vars(obj)
    except TypeError:
        return {"repr": repr(obj)}


def _call(target: Any, method: str, *args: Any) -> Any:
    """Call `target.method(*args)` if present; tolerate arity mismatch."""
    fn = getattr(target, method, None)
    if fn is None:
        return None
    try:
        return fn(*args)
    except TypeError:
        try:
            return fn()
        except Exception:
            return None


def _publish(bus: Any, channel: str, payload: dict[str, Any]) -> None:
    """Try publish/pub/send on a duck-typed bus."""
    for name in ("publish", "pub", "send"):
        fn = getattr(bus, name, None)
        if fn is not None:
            try:
                fn(channel, payload)
            except Exception:
                pass
            return


def _is_done(action: Any) -> bool:
    """Detect a Done sentinel from skill.act."""
    if action is None:
        return False
    if type(action).__name__ == "Done":
        return True
    if isinstance(action, dict) and action.get("kind") == "done":
        return True
    return False


def _decision_retry(d: Any) -> bool:
    """Read .retry from a RetryDecision-like object."""
    if d is None:
        return False
    if hasattr(d, "retry"):
        return bool(d.retry)
    if isinstance(d, dict):
        return bool(d.get("retry", False))
    return False


def _decision_strategy(d: Any, fallback: str) -> str:
    """Read .strategy from a RetryDecision-like object."""
    if d is None:
        return fallback
    val = getattr(d, "strategy", None) if not isinstance(d, dict) else d.get("strategy")
    return str(val) if val else fallback


def _action_vec(action: Any) -> Optional[list[float]]:
    """Pull the joint vec out of an Action-like object."""
    if action is None:
        return None
    v = action.get("vec") if isinstance(action, dict) else getattr(action, "vec", None)
    if v is None:
        return None
    try:
        return [float(x) for x in v]
    except (TypeError, ValueError):
        return None


def _action_to_payload(action: Any, trial_id: str, seq: int) -> dict[str, Any]:
    """Convert an Action-like object into a §8.2 bus payload dict."""
    if isinstance(action, dict):
        payload = dict(action)
    else:
        payload = _coerce_dict(action) or {
            "kind": getattr(action, "kind", "joint"),
            "vec": list(getattr(action, "vec", []) or []),
            "source": getattr(action, "source", "skill"),
        }
    payload.setdefault("trial_id", trial_id)
    payload.setdefault("seq", seq)
    payload.setdefault("source", "skill")
    return payload


def _action_summary(action: Any) -> dict[str, Any]:
    """Compact summary used in actions.jsonl."""
    if isinstance(action, dict):
        return {k: action.get(k) for k in ("kind", "vec", "source")}
    return {k: getattr(action, k, None) for k in ("kind", "vec", "source")}


def _obs_field(obs: Any, name: str) -> Optional[list[float]]:
    """Read proprio.<name> from an ObservationFrame-like obs."""
    if obs is None:
        return None
    proprio = obs.get("proprio") if isinstance(obs, dict) else getattr(obs, "proprio", None)
    if proprio is None:
        return None
    if isinstance(proprio, dict):
        return proprio.get(name)
    return getattr(proprio, name, None)


def _obs_image(obs: Any, cam: str) -> Optional[bytes]:
    """Pull JPEG bytes for `cam` from obs.images (path or inline bytes)."""
    if obs is None:
        return None
    images = obs.get("images") if isinstance(obs, dict) else getattr(obs, "images", None)
    if images is None:
        return None
    entry = images.get(cam) if isinstance(images, dict) else getattr(images, cam, None)
    if isinstance(entry, (bytes, bytearray)):
        return bytes(entry)
    if isinstance(entry, str) and entry:
        try:
            return Path(entry).read_bytes()
        except OSError:
            return None
    if isinstance(entry, dict):
        b = entry.get("bytes")
        if isinstance(b, (bytes, bytearray)):
            return bytes(b)
        p = entry.get("path")
        if isinstance(p, str) and p:
            try:
                return Path(p).read_bytes()
            except OSError:
                return None
    return None


class TrialRunner:
    """Per-trial orchestrator (planning §38.3)."""

    def __init__(
        self,
        bus: Any,
        skill: Any,
        *,
        runs_root: Union[str, os.PathLike[str]],
        exp_id: str,
        skill_version: str = "",
        latest_obs: Optional[Callable[[], Any]] = None,
        clock: Optional[Callable[[], float]] = None,
        sleep: Optional[Callable[[float], None]] = None,
        tick_hz: float = 10.0,
        skill_meta: Optional[dict[str, Any]] = None,
    ) -> None:
        """Wire dependencies; skill is duck-typed per §38.1."""
        self.bus = bus
        self.skill = skill
        self.runs_root = Path(runs_root)
        self.exp_id = exp_id
        self.skill_version = skill_version
        self._latest_obs = latest_obs or (lambda: None)
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self.tick_dt = 1.0 / float(tick_hz)
        meta = skill_meta if skill_meta is not None else _coerce_dict(
            getattr(skill, "metadata", None) or getattr(skill, "meta", None),
        )
        self.skill_meta = meta if isinstance(meta, dict) else {}
        self.policy = _RetryPolicy.from_env().merge_skill(self.skill_meta)

    # -- public entry point --------------------------------------------------

    def run(self, trial: Any) -> dict[str, Any]:
        """Run one trial end-to-end; return a §8.4 TrialResult-shaped dict."""
        spec = _coerce_dict(trial)
        trial_id = spec.get("trial_id") or new_trial_id("trial")
        spec["trial_id"] = trial_id
        skill_name = spec.get("skill") or getattr(self.skill, "name", "unknown")
        spec.setdefault("skill", skill_name)
        spec.setdefault("skill_version", self.skill_version)
        conditions = dict(spec.get("conditions") or {})

        trial_dir = self.runs_root / self.exp_id / "trials" / trial_id
        trial_dir.mkdir(parents=True, exist_ok=True)
        episode_path = trial_dir / "episode.h5"

        sidecars = TrialSidecars(trial_dir)
        writer = H5EpisodeWriter(episode_path)
        writer.open(trial_id, self.exp_id, skill_name, self.skill_version)
        wrote_any = False

        _publish(self.bus, CTL_TRIAL_START, spec)
        sidecars.log_event("trial.start", exp_id=self.exp_id, trial_id=trial_id,
                           data={"skill": skill_name, "conditions": conditions})

        t_start = self._clock()
        attempts: list[_AttemptOutcome] = []
        outcome = "failure_exception"
        try:
            _call(self.skill, "setup", trial)
            _publish(self.bus, CTL_TRIAL_GO, {"trial_id": trial_id})
            sidecars.log_event("trial.go", exp_id=self.exp_id, trial_id=trial_id)

            strategy = "default"
            while True:
                idx = len(attempts)
                if idx >= self.policy.max_attempts:
                    sidecars.log_event("trial.attempt.cap", exp_id=self.exp_id,
                                       trial_id=trial_id,
                                       data={"max_attempts": self.policy.max_attempts})
                    break
                if (self._clock() - t_start) >= self.policy.trial_timeout_s:
                    sidecars.log_event("trial.trial_timeout", exp_id=self.exp_id,
                                       trial_id=trial_id,
                                       data={"elapsed_s": self._clock() - t_start})
                    break

                out, w = self._run_attempt(idx, strategy, writer, sidecars, trial_id)
                wrote_any = wrote_any or w
                attempts.append(out)
                sidecars.log_event(
                    "trial.attempt.end", exp_id=self.exp_id, trial_id=trial_id,
                    data={"attempt": out.attempt, "success": out.success,
                          "reason": out.reason, "strategy": out.strategy,
                          "duration_s": out.duration_s, "ticks": out.ticks},
                )
                if out.success:
                    break
                decision = _call(self.skill, "on_attempt_end",
                                 self._outcome_payload(out))
                if not _decision_retry(decision):
                    break
                strategy = _decision_strategy(decision, strategy)
                self._prepare_for_retry(decision, sidecars, trial_id, idx + 1)

            if any(a.success for a in attempts):
                outcome = "success"
            elif (self._clock() - t_start) >= self.policy.trial_timeout_s:
                outcome = "failure_timeout"
            else:
                outcome = "failure_max_retries"
        except Exception as exc:  # noqa: BLE001
            outcome = "failure_exception"
            sidecars.log_event(
                "trial.exception", level="error", exp_id=self.exp_id,
                trial_id=trial_id,
                data={"err": str(exc), "trace": traceback.format_exc()},
            )
        finally:
            _call(self.skill, "teardown", trial)
            if not wrote_any:
                self._write_seed_tick(writer)
            try:
                writer.close(outcome, conditions)
            except Exception as exc:  # noqa: BLE001
                sidecars.log_event("trial.episode.close_error", level="error",
                                   exp_id=self.exp_id, trial_id=trial_id,
                                   data={"err": str(exc)})
            _publish(self.bus, CTL_TRIAL_STOP,
                     {"trial_id": trial_id, "cause": outcome})

        duration_s = self._clock() - t_start
        result = self._result_dict(trial_id, outcome, duration_s, attempts,
                                   str(episode_path))
        _publish(self.bus, CTL_TRIAL_RESULT, result)
        sidecars.log_event("trial.result", exp_id=self.exp_id, trial_id=trial_id,
                           data={"outcome": outcome, "duration_s": duration_s,
                                 "n_attempts": len(attempts)})
        sidecars.write_trial_json(spec, result)
        sidecars.close()
        return result

    # -- attempt loop --------------------------------------------------------

    def _run_attempt(
        self, idx: int, strategy: str,
        writer: H5EpisodeWriter, sidecars: TrialSidecars, trial_id: str,
    ) -> tuple[_AttemptOutcome, bool]:
        """One attempt: tick skill until done / failed / timed out."""
        t0 = self._clock()
        deadline = t0 + self.policy.attempt_timeout_s
        plan: Any = None
        ticks = 0
        wrote = False
        sidecars.log_event("attempt.start", exp_id=self.exp_id, trial_id=trial_id,
                           data={"attempt": idx, "strategy": strategy})

        while self._clock() < deadline:
            obs = self._latest_obs()
            perc = _call(self.skill, "perceive", obs)
            if plan is None:
                plan = _call(self.skill, "plan", perc, idx, strategy)

            if bool(_call(self.skill, "success", obs, perc)):
                return _AttemptOutcome(idx, True, None, strategy,
                                       self._clock() - t0, ticks), wrote
            reason = _call(self.skill, "failure", obs, perc)
            if reason:
                return _AttemptOutcome(idx, False, str(reason), strategy,
                                       self._clock() - t0, ticks), wrote

            action = _call(self.skill, "act", plan, obs)
            if _is_done(action):
                return _AttemptOutcome(idx, True, None, strategy,
                                       self._clock() - t0, ticks), wrote
            if action is not None:
                _publish(self.bus, ACT_CMD,
                         _action_to_payload(action, trial_id, ticks))
                sidecars.action({"trial_id": trial_id, "attempt": idx,
                                 "seq": ticks, "action": _action_summary(action)})
                wrote = wrote | self._write_episode_tick(writer, action, obs)

            ticks += 1
            self._sleep(self.tick_dt)

        return _AttemptOutcome(idx, False, "attempt_timeout", strategy,
                               self._clock() - t0, ticks), wrote

    # -- helpers -------------------------------------------------------------

    def _prepare_for_retry(self, decision: Any, sidecars: TrialSidecars,
                           trial_id: str, next_idx: int) -> None:
        """Apply retreat + perturbation; emit retry.prepare event."""
        scale = self.policy.perturb_xy_m * max(1, next_idx)
        info = {"retreat_m": self.policy.retreat_m, "perturb_xy_m": scale,
                "perturb_yaw_rad": self.policy.perturb_yaw_rad,
                "decision": _coerce_dict(decision)}
        sidecars.log_event(
            "trial.retry.prepare", exp_id=self.exp_id, trial_id=trial_id,
            data={**info, "attempt": next_idx,
                  "strategy": _decision_strategy(decision, "")},
        )
        _call(self.skill, "prepare_for_retry", info)

    def _write_episode_tick(self, writer: H5EpisodeWriter,
                            action: Any, obs: Any) -> bool:
        """Best-effort append of one tick; tolerant of missing fields."""
        try:
            vec = _action_vec(action)
            qpos = _obs_field(obs, "qpos")
            qvel = _obs_field(obs, "qvel")
            c1 = _obs_image(obs, "cam_1")
            c2 = _obs_image(obs, "cam_2")
            if not all([vec, qpos, qvel, c1, c2]):
                return False
            writer.append_tick(vec, qpos, qvel, c1, c2)
            return True
        except Exception:
            return False

    @staticmethod
    def _write_seed_tick(writer: H5EpisodeWriter) -> None:
        """Write a 1-tick zero frame so failed trials still have shape info."""
        try:
            import io
            import numpy as np
            from PIL import Image
            buf = io.BytesIO()
            Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(buf, format="JPEG")
            jpg = buf.getvalue()
            writer.append_tick([0.0] * 6, [0.0] * 6, [0.0] * 6, jpg, jpg)
        except Exception:
            pass

    @staticmethod
    def _outcome_payload(o: _AttemptOutcome) -> dict[str, Any]:
        """AttemptOutcome dict handed to skill.on_attempt_end."""
        return {"attempt": o.attempt, "success": o.success, "reason": o.reason,
                "strategy": o.strategy, "duration_s": o.duration_s, "ticks": o.ticks}

    @staticmethod
    def _attempt_dict(a: _AttemptOutcome) -> dict[str, Any]:
        """Per-attempt entry for the result.attempts list (§38.8)."""
        return {"attempt": a.attempt,
                "outcome": "success" if a.success else "failure",
                "reason": a.reason, "strategy": a.strategy,
                "duration_s": a.duration_s, "ticks": a.ticks}

    @classmethod
    def _result_dict(cls, trial_id: str, outcome: str, duration_s: float,
                     attempts: list[_AttemptOutcome], episode_path: str
                     ) -> dict[str, Any]:
        """Serialize TrialResult per §8.4."""
        return {
            "trial_id": trial_id, "outcome": outcome,
            "duration_s": duration_s,
            "metrics": {"n_attempts": len(attempts)},
            "episode_path": episode_path,
            "rosbag_path": None, "video_paths": [],
            "replan_count": 0, "judge_notes": None,
            "attempts": [cls._attempt_dict(a) for a in attempts],
        }


__all__ = ["TrialRunner"]
