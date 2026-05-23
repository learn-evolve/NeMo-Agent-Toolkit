"""bt_compile — JSON behavior tree → py_trees graph.

The LLM-editable substrate is the JSON tree (validated against
`contracts/bt.schema.json`). This module compiles that JSON into a
runnable `py_trees.behaviour.Behaviour` graph; the behavior-tree-runner skill
ticks it via `py_trees.trees.BehaviourTree`.

Two API surfaces:

  compile_tree(json_tree, ctx, *, base_dir) -> py_trees.behaviour.Behaviour
      Build a graph and return its root. `ctx` is a shared TickCtx-like
      object (narration + redis handle + blackboard dict) that leaves
      capture by closure. `base_dir` resolves Subtree paths.

  load_and_compile(path, ctx) -> tuple[dict, py_trees.behaviour.Behaviour]
      Convenience: read JSON, validate, expand Subtrees, compile.

Schema-side node types (`contracts/bt.schema.json`) map as follows:

  sequence / selector       → py_trees.composites.Sequence / Selector (memory=True)
  parallel                  → py_trees.composites.Parallel
  retry                     → py_trees.decorators.Retry
  inverter                  → py_trees.decorators.Inverter
  timeout (ticks)           → TickTimeout (custom; py_trees.Timeout is wall-clock)
  always_success / failure  → AlwaysSuccess / AlwaysFailure
  wait                      → Wait
  fake_motion               → FakeMotion
  service_check             → ServiceCheck
  skill                     → SkillLeaf
  bus_emit                  → BusEmit
  llm_decision              → LLMDecision
  subtree                   → expanded at compile time (no runtime node)

Adding a new leaf is two edits: append a `Leaf<Name>` to the schema and a
case to `_compile_node`. The runtime is otherwise untouched.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import jsonschema
import py_trees
from py_trees import common as pt_common


DEFAULT_REASONING_MODEL = os.environ.get(
    "HARNESS_BT_RESPONDER_MODEL",
    os.environ.get("HARNESS_REASONING_MODEL", "gpt-5.4-mini"),
)


# ── ctx (passed to every leaf via closure) ───────────────────────────────────


@dataclass
class TickCtx:
    """Shared state every leaf can read/write. Narration + redis are
    optional (leaves degrade gracefully when absent)."""
    narration: Any = None
    redis: Any = None
    blackboard: dict = field(default_factory=dict)
    skills_root: Path = field(
        default_factory=lambda: Path.home() / "skills"
    )
    harness_root: Path = field(
        default_factory=lambda: Path.home() / ".learning-harness"
    )


# ── schema validation ───────────────────────────────────────────────────────


def _schema_path() -> Path:
    return Path.home() / ".learning-harness" / "contracts" / "bt.schema.json"


_SCHEMA_CACHE: Optional[dict] = None


def _schema() -> dict:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        _SCHEMA_CACHE = json.loads(_schema_path().read_text())
    return _SCHEMA_CACHE


def validate_tree(tree: dict) -> Optional[str]:
    """Return None if valid, else a human-readable failure path."""
    try:
        jsonschema.validate(instance=tree, schema=_schema())
        return None
    except jsonschema.ValidationError as exc:
        return f"{'/'.join(str(p) for p in exc.absolute_path)}: {exc.message}"


# ── subtree expansion (compile-time, no runtime node) ───────────────────────


def _expand_subtrees(node: dict, base_dir: Path, seen: set[Path]) -> dict:
    """Walk `node`; replace every {type:"subtree", path:...} with the
    referenced tree's root. Cycle-safe via `seen`."""
    if not isinstance(node, dict):
        return node

    if node.get("type") == "subtree":
        path_str = node.get("path")
        if not path_str:
            raise ValueError("subtree node missing 'path'")
        ref = (base_dir / path_str).resolve()
        if ref in seen:
            raise ValueError(f"subtree cycle detected: {ref}")
        if not ref.is_file():
            raise ValueError(f"subtree not found: {ref}")
        seen = seen | {ref}
        child_tree = json.loads(ref.read_text())
        err = validate_tree(child_tree)
        if err is not None:
            raise ValueError(f"subtree {ref.name} fails schema: {err}")
        return _expand_subtrees(child_tree["root"], ref.parent, seen)

    out: dict = {k: v for k, v in node.items() if k != "children" and k != "child"}
    if "children" in node:
        out["children"] = [
            _expand_subtrees(c, base_dir, seen) for c in node["children"]
        ]
    if "child" in node:
        out["child"] = _expand_subtrees(node["child"], base_dir, seen)
    return out


# ── leaves (py_trees.behaviour.Behaviour subclasses) ────────────────────────


class _CtxLeaf(py_trees.behaviour.Behaviour):
    """Base for our custom leaves — carries a TickCtx ref."""

    def __init__(self, name: str, ctx: TickCtx):
        super().__init__(name=name)
        self.ctx = ctx


class AlwaysSuccess(_CtxLeaf):
    def update(self) -> pt_common.Status:
        return pt_common.Status.SUCCESS


class AlwaysFailure(_CtxLeaf):
    def update(self) -> pt_common.Status:
        return pt_common.Status.FAILURE


class Wait(_CtxLeaf):
    """RUNNING for N ticks, then SUCCESS."""

    def __init__(self, name: str, ctx: TickCtx, ticks: int):
        super().__init__(name=name, ctx=ctx)
        self.budget = int(ticks)
        self._spent = 0

    def initialise(self) -> None:
        self._spent = 0

    def update(self) -> pt_common.Status:
        self._spent += 1
        if self._spent >= self.budget:
            return pt_common.Status.SUCCESS
        return pt_common.Status.RUNNING


class FakeMotion(_CtxLeaf):
    """Test leaf — increments an attempt counter in the blackboard."""

    def __init__(self, name: str, ctx: TickCtx, succeed_at_attempt: int,
                 tick_cost: int = 1):
        super().__init__(name=name, ctx=ctx)
        self.target = int(succeed_at_attempt)
        self.cost = int(tick_cost)
        self._spent = 0

    def initialise(self) -> None:
        self._spent = 0

    def update(self) -> pt_common.Status:
        self._spent += 1
        if self._spent < self.cost:
            return pt_common.Status.RUNNING
        key = f"fake_motion.{self.name}.attempts"
        self.ctx.blackboard[key] = self.ctx.blackboard.get(key, 0) + 1
        attempts = self.ctx.blackboard[key]
        self._spent = 0
        if attempts >= self.target:
            return pt_common.Status.SUCCESS
        return pt_common.Status.FAILURE


class ServiceCheck(_CtxLeaf):
    """Check that a harness-supervised service is alive. Never spawns."""

    def __init__(self, name: str, ctx: TickCtx, service: str,
                 pid_file: Optional[str] = None):
        super().__init__(name=name, ctx=ctx)
        self.service = service
        self.pid_file = pid_file

    def _candidate_pidfiles(self) -> list[Path]:
        if self.pid_file:
            return [Path(self.pid_file).expanduser()]

        state = Path(os.environ.get(
            "HARNESS_STATE", str(self.ctx.harness_root / "state")
        ))
        agents = state / "agents"
        candidates = [
            agents / "continuous" / f"{self.service}.pid",
            agents / f"{self.service}.pid",
        ]
        # low-ingest also writes its historical pidfile here; keep the
        # health check compatible with either supervisor convention.
        if self.service == "low-ingest":
            candidates.append(agents / "learn.pid")
        return candidates

    @staticmethod
    def _pid_alive(path: Path) -> bool:
        try:
            pid = int(path.read_text().strip())
        except (OSError, ValueError):
            return False
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def update(self) -> pt_common.Status:
        for path in self._candidate_pidfiles():
            if self._pid_alive(path):
                return pt_common.Status.SUCCESS
        if self.ctx.narration is not None:
            self.ctx.narration.say(
                f"service_check {self.service!r}: not running",
                level="error",
            )
        return pt_common.Status.FAILURE


class SkillLeaf(_CtxLeaf):
    """Spawn ~/skills/<skill>/skill.py as a subprocess. RUNNING while alive.

    Captures the subprocess's stdout+stderr to a stable log path at
    ``runs/_logs/skills/<skill>/latest.log`` so:
      • the harness operator can tail what each skill is actually doing,
      • high-skill-author picks it up as failure context on the next invoke.
    """

    def __init__(self, name: str, ctx: TickCtx, skill: str,
                 args: Optional[list[str]] = None, timeout_s: float = 30.0):
        super().__init__(name=name, ctx=ctx)
        self.skill = skill
        self.args = list(args or [])
        self.timeout_s = float(timeout_s)
        self._proc: Optional[subprocess.Popen] = None
        self._start_t: float = 0.0
        self._log_path: Optional[Path] = None
        self._log_fh = None

    def initialise(self) -> None:
        self._cleanup()

    def terminate(self, new_status: pt_common.Status) -> None:
        if new_status != pt_common.Status.RUNNING:
            self._cleanup()

    def _cleanup(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass
        self._proc = None
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None

    def _open_log(self) -> "subprocess.IO":  # type: ignore[name-defined]
        log_dir = self.ctx.harness_root / "runs" / "_logs" / "skills" / self.skill
        log_dir.mkdir(parents=True, exist_ok=True)
        self._log_path = log_dir / "latest.log"
        # Truncate on each spawn so the file is "this invocation's log".
        fh = open(self._log_path, "wb", buffering=0)
        header = (
            f"--- {self.skill} spawn {time.strftime('%Y-%m-%dT%H:%M:%S')} "
            f"args={self.args} ---\n"
        ).encode()
        fh.write(header)
        return fh

    def update(self) -> pt_common.Status:
        if self._proc is None:
            if self.skill == "harness":
                cmd = [str(self.ctx.harness_root / "bin" / "harness"), *self.args]
                script = self.ctx.harness_root / "bin" / "harness"
            else:
                script = self.ctx.skills_root / self.skill / "skill.py"
                cmd = [sys.executable, str(script), *self.args]
            if not script.is_file():
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"skill leaf {self.skill!r}: missing {script}",
                        level="error")
                return pt_common.Status.FAILURE
            try:
                self._log_fh = self._open_log()
            except OSError:
                self._log_fh = None
            env = os.environ.copy()
            if self.ctx.blackboard.get("_trial_id"):
                env["HARNESS_TRIAL_ID"] = str(self.ctx.blackboard["_trial_id"])
            if self.ctx.blackboard.get("_exp_id"):
                env["HARNESS_EXP_ID"] = str(self.ctx.blackboard["_exp_id"])
            self._proc = subprocess.Popen(
                cmd,
                stdout=self._log_fh or subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                env=env,
            )
            self._start_t = time.time()
            return pt_common.Status.RUNNING
        rc = self._proc.poll()
        if rc is None:
            if time.time() - self._start_t > self.timeout_s:
                self._cleanup()
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"skill leaf {self.skill!r}: timeout after "
                        f"{self.timeout_s:.1f}s (log: {self._log_path})",
                        level="error")
                return pt_common.Status.FAILURE
            return pt_common.Status.RUNNING
        self._proc = None
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None
        if rc == 0:
            if self.ctx.narration is not None:
                self.ctx.narration.say(
                    f"skill {self.skill!r}: OK (log: {self._log_path})")
            return pt_common.Status.SUCCESS
        # FAILURE: surface the tail of the log via narration so it lands
        # on evt.log → log-stream → trial dir, and the next author invoke
        # sees it as failure context.
        tail = ""
        if self._log_path and self._log_path.is_file():
            try:
                lines = self._log_path.read_text(errors="replace").splitlines()
                tail = "\n".join(lines[-12:])
            except OSError:
                pass
        if self.ctx.narration is not None:
            self.ctx.narration.say(
                f"skill {self.skill!r} FAILED rc={rc} "
                f"(log: {self._log_path}); tail:\n{tail}",
                level="error")
        return pt_common.Status.FAILURE


class BusEmit(_CtxLeaf):
    """Publish a JSON payload to a Redis channel. Always SUCCESS."""

    def __init__(self, name: str, ctx: TickCtx, channel: str, payload: dict):
        super().__init__(name=name, ctx=ctx)
        self.channel = channel
        self.payload = payload

    def update(self) -> pt_common.Status:
        payload = dict(self.payload)
        if self.channel == "ctl.trial.start":
            trial_id = payload.get("trial_id") or self.ctx.blackboard.get("_trial_id")
            if not trial_id:
                trial_id = f"trial-{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"
            payload["trial_id"] = trial_id
            payload.setdefault("exp_id", self.ctx.blackboard.get("_exp_id") or "bt-default")
            self.ctx.blackboard["_trial_id"] = payload["trial_id"]
            self.ctx.blackboard["_exp_id"] = payload["exp_id"]
        elif self.channel in {"ctl.trial.go", "ctl.trial.stop", "ctl.trial.result"}:
            if "trial_id" not in payload and self.ctx.blackboard.get("_trial_id"):
                payload["trial_id"] = self.ctx.blackboard["_trial_id"]
            if "exp_id" not in payload and self.ctx.blackboard.get("_exp_id"):
                payload["exp_id"] = self.ctx.blackboard["_exp_id"]
        if self.ctx.redis is not None:
            try:
                self.ctx.redis.publish(
                    self.channel,
                    json.dumps(payload, separators=(",", ":")),
                )
            except Exception:
                pass
        elif self.ctx.narration is not None:
            self.ctx.narration.say(
                f"bus_emit (no redis): {self.channel} <- {payload}")
        return pt_common.Status.SUCCESS


class BusWait(_CtxLeaf):
    """Block until a message arrives on `channel` (or timeout).

    This is how the BT planner *observes* the continuous planner without
    calling blocking skills. On `initialise()` we subscribe to the channel
    and remember the start time. Each `update()` drains pending messages
    via the listener thread's per-leaf queue on the blackboard. If a
    matching message arrives within `timeout_ticks`, SUCCESS; otherwise
    FAILURE.

    Optional `match` is a dict of {key: value} pairs that must equal-match
    against the parsed JSON payload (use to discriminate between e.g.
    ctl.task.complete events for different focus colors). When `match` is
    omitted, any payload on the channel succeeds.

    Ticks are nominally ~10Hz from behavior-tree-runner, so timeout_ticks=600 ≈ 60s.
    """

    def __init__(self, name: str, ctx: TickCtx, channel: str,
                 timeout_ticks: int = 600,
                 match: Optional[dict] = None):
        super().__init__(name=name, ctx=ctx)
        self.channel = channel
        self.timeout_ticks = int(timeout_ticks)
        self.match = match or {}
        self._tick_count = 0
        self._subscribed = False
        self._queue_key = f"_bus_wait_q::{id(self)}"

    def _payload_matches(self, payload) -> bool:
        if not self.match:
            return True
        if not isinstance(payload, dict):
            return False
        for k, v in self.match.items():
            if payload.get(k) != v:
                return False
        return True

    def _ensure_subscriber(self) -> None:
        """Create a per-leaf message queue on the blackboard. The runner's
        bus listener thread (started in run_tree when any bus_wait exists)
        appends messages here."""
        if self._subscribed:
            return
        bb = self.ctx.blackboard
        # bus_wait_subs: { channel: [ (leaf_id, queue_key) ... ] }
        subs = bb.setdefault("bus_wait_subs", {})
        subs.setdefault(self.channel, []).append((id(self), self._queue_key))
        bb.setdefault(self._queue_key, [])
        self._subscribed = True

    def initialise(self) -> None:
        self._tick_count = 0
        self._ensure_subscriber()
        # Drain anything stale from a previous run.
        self.ctx.blackboard[self._queue_key] = []

    def update(self) -> pt_common.Status:
        self._ensure_subscriber()
        self._tick_count += 1
        queue = self.ctx.blackboard.get(self._queue_key, [])
        # Consume in order; succeed on the first match.
        while queue:
            raw = queue.pop(0)
            try:
                payload = json.loads(raw)
            except Exception:
                payload = raw
            if self._payload_matches(payload):
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"bus_wait[{self.channel}] matched after "
                        f"{self._tick_count} ticks: {payload!r}")
                return pt_common.Status.SUCCESS
        if self._tick_count >= self.timeout_ticks:
            if self.ctx.narration is not None:
                self.ctx.narration.say(
                    f"bus_wait[{self.channel}] timed out after "
                    f"{self.timeout_ticks} ticks", level="warn")
            return pt_common.Status.FAILURE
        return pt_common.Status.RUNNING

    def terminate(self, new_status) -> None:  # pragma: no cover
        # Unsubscribe — the queue is left in place but no further messages
        # will be appended once subs entry is removed.
        bb = self.ctx.blackboard
        subs = bb.get("bus_wait_subs", {})
        entries = subs.get(self.channel, [])
        subs[self.channel] = [e for e in entries if e[0] != id(self)]
        if not subs[self.channel]:
            subs.pop(self.channel, None)


_LLM_REQUEST_CHANNEL = "ctl.agent.llm-leaf.request"
_LLM_TICK_TIMEOUT_S = 30.0


class LLMDecision(_CtxLeaf):
    """Event-driven LLM leaf.

    On entry: publish a request and return RUNNING. On subsequent ticks:
    check `ctx.blackboard['llm_replies'][corr_id]`. If present + schema-
    validates, return SUCCESS. If absent past timeout, FAILURE.

    Replies are drained by a listener thread `ctx.blackboard['_llm_listener']`
    started by the runner when the tree contains any llm_decision node and
    redis is reachable. Without a listener, the leaf synthesizes a stub
    reply so tests can exercise the tree.
    """

    def __init__(self, name: str, ctx: TickCtx, prompt: str,
                 output_schema_ref: Optional[str] = None,
                 model: str = DEFAULT_REASONING_MODEL,
                 cache_key: Optional[str] = None):
        super().__init__(name=name, ctx=ctx)
        self.prompt = prompt
        self.schema_ref = output_schema_ref
        self.model = model
        self.cache_key = cache_key or name
        self._corr_id: Optional[str] = None
        self._sent_t: float = 0.0

    def initialise(self) -> None:
        self._corr_id = None
        self._sent_t = 0.0

    def _stub_reply(self) -> dict:
        return {"stub": True, "model": self.model, "cache_key": self.cache_key}

    def _validate_reply(self, reply: dict) -> Optional[str]:
        if not self.schema_ref:
            return None
        ref = Path(self.schema_ref)
        if not ref.is_absolute():
            ref = self.ctx.harness_root / ref
        if not ref.is_file():
            return f"schema_ref not found: {ref}"
        try:
            schema = json.loads(ref.read_text())
            jsonschema.validate(instance=reply, schema=schema)
        except jsonschema.ValidationError as exc:
            return f"reply violates {ref.name}: {exc.message}"
        except Exception as exc:
            return f"schema load error: {exc}"
        return None

    def update(self) -> pt_common.Status:
        decisions = self.ctx.blackboard.setdefault("llm_decisions", {})
        if self.cache_key in decisions:
            return pt_common.Status.SUCCESS

        replies = self.ctx.blackboard.setdefault("llm_replies", {})

        if self._corr_id is None:
            self._corr_id = f"{self.cache_key}.{uuid.uuid4().hex[:8]}"
            self._sent_t = time.time()
            req = {
                "corr_id": self._corr_id, "cache_key": self.cache_key,
                "prompt": self.prompt, "model": self.model,
                "output_schema_ref": self.schema_ref,
                "tree_id": self.ctx.blackboard.get("_tree_id"),
            }
            if (self.ctx.redis is not None
                    and self.ctx.blackboard.get("_llm_listener")):
                try:
                    self.ctx.redis.publish(
                        _LLM_REQUEST_CHANNEL,
                        json.dumps(req, separators=(",", ":")),
                    )
                    return pt_common.Status.RUNNING
                except Exception as exc:
                    if self.ctx.narration is not None:
                        self.ctx.narration.say(
                            f"llm_decision: publish failed ({exc}); stub",
                            level="warn")
            # No live responder → synthesize a stub for next tick.
            replies[self._corr_id] = self._stub_reply()
            return pt_common.Status.RUNNING

        reply = replies.pop(self._corr_id, None)
        if reply is None:
            if time.time() - self._sent_t > _LLM_TICK_TIMEOUT_S:
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"llm_decision {self.name!r}: timed out",
                        level="error")
                return pt_common.Status.FAILURE
            return pt_common.Status.RUNNING

        err = self._validate_reply(reply)
        if err is not None:
            if self.ctx.narration is not None:
                self.ctx.narration.say(
                    f"llm_decision {self.name!r}: {err}", level="error")
            return pt_common.Status.FAILURE

        decisions[self.cache_key] = reply
        return pt_common.Status.SUCCESS


# ── wall-clock wait + push-and-prune (janitor leaves) ──────────────────────


class WaitSeconds(_CtxLeaf):
    """Wall-clock gate. RUNNING until N seconds elapse since initialise(), then SUCCESS.
    Independent of tick rate — use to schedule periodic work without relying on
    a stable Hz."""

    def __init__(self, name: str, ctx: TickCtx, seconds: float):
        super().__init__(name=name, ctx=ctx)
        self.seconds = float(seconds)
        self._start_t: float = 0.0

    def initialise(self) -> None:
        self._start_t = time.time()

    def update(self) -> pt_common.Status:
        if time.time() - self._start_t >= self.seconds:
            return pt_common.Status.SUCCESS
        return pt_common.Status.RUNNING


class PushAndPrune(_CtxLeaf):
    """Janitor leaf: scan runs/ for trial dirs older than min_age_s; for each,
    advance through phases (push → verify → prune). Each phase writes a marker
    so the work is idempotent across ticks and process restarts. SUCCESS once
    the batch up to max_per_tick has progressed; FAILURE on transport error."""

    def __init__(self, name: str, ctx: TickCtx, *,
                 min_age_s: float = 3600.0,
                 max_per_tick: int = 8,
                 require_confirm: bool = True,
                 dry_run: bool = False,
                 delete_h5_on_failure: bool = True):
        super().__init__(name=name, ctx=ctx)
        self.min_age_s = float(min_age_s)
        self.max_per_tick = int(max_per_tick)
        self.require_confirm = bool(require_confirm)
        self.dry_run = bool(dry_run)
        self.delete_h5_on_failure = bool(delete_h5_on_failure)

    # ---- phase helpers -------------------------------------------------

    def _candidates(self) -> list[Path]:
        runs_root = self.ctx.harness_root / "runs"
        if not runs_root.is_dir():
            return []
        cands: list[Path] = []
        now = time.time()
        for tj in runs_root.glob("**/trials/*/trial.json"):
            td = tj.parent
            try:
                d = json.loads(tj.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            closed_ts = d.get("closed_ts")
            if not closed_ts:
                continue
            if (now - float(closed_ts)) < self.min_age_s:
                continue
            # Skip if already fully drained (verified AND pruned)
            if (td / ".hf_verified").is_file() and (td / ".pruned").is_file():
                continue
            cands.append(td)
        return cands

    def _hf_push(self, trial_dir: Path) -> Optional[str]:
        """Push trial dir to HF dataset. Returns commit URL on success, raises on error."""
        if self.dry_run:
            return f"dry-run://{trial_dir.name}"

        # Lazy import to keep tree-validation cheap when HF lib isn't installed.
        from huggingface_hub import upload_folder  # type: ignore[import-not-found]

        token = os.environ.get("HF_TOKEN")
        if not token:
            raise RuntimeError("no HF_TOKEN env var")

        # Repo per skill (same convention as episode-close.skill._repo_id_for).
        ns = os.environ.get("HARNESS_HF_NAMESPACE", "marswhite-bot")
        skill = "unknown"
        try:
            spec = json.loads((trial_dir / "trial.json").read_text()).get("spec") or {}
            skill = spec.get("skill") or skill
            exp_id = spec.get("exp_id") or "unknown"
        except (OSError, json.JSONDecodeError):
            exp_id = "unknown"
        repo_id = f"{ns}/skill-{skill}-episodes"

        # First write/refresh the index so it lands in the commit
        try:
            from harness import trial_index  # local import to avoid cycle at module load
            trial_index.write_index(trial_dir)
        except Exception:
            pass

        res = upload_folder(
            folder_path=str(trial_dir),
            repo_id=repo_id,
            repo_type="dataset",
            commit_message=f"trial {trial_dir.name} (janitor batch)",
            token=token,
            path_in_repo=f"exp-{exp_id}/{trial_dir.name}",
        )
        url = getattr(res, "commit_url", None) or str(res)
        return url

    def _hf_verify(self, trial_dir: Path, pushed_info: dict) -> bool:
        """Confirm the trial showed up in the repo via list_repo_files."""
        if self.dry_run:
            return True
        from huggingface_hub import HfApi  # type: ignore[import-not-found]
        token = os.environ.get("HF_TOKEN")
        repo_id = pushed_info.get("repo_id")
        path_prefix = pushed_info.get("path_in_repo")
        if not (repo_id and path_prefix):
            return False
        try:
            files = HfApi().list_repo_files(repo_id=repo_id, repo_type="dataset",
                                            token=token)
        except Exception:
            return False
        # The trial dir's trial.json should be in the listing under path_prefix
        return any(p.startswith(path_prefix) and p.endswith("trial.json")
                   for p in files)

    def _prune(self, trial_dir: Path, outcome: str) -> dict:
        """Delete heavy files from trial_dir. Returns {removed_paths, freed_b}."""
        freed = 0
        removed: list[str] = []
        # 1. Bag dir (always — bag is on HF now)
        bag = trial_dir / "bag"
        if bag.is_dir():
            for p in bag.rglob("*"):
                if p.is_file():
                    try:
                        freed += p.stat().st_size
                    except OSError:
                        pass
            if not self.dry_run:
                import shutil
                shutil.rmtree(bag, ignore_errors=True)
            removed.append("bag/")
        # 2. HDF5 only on failure (keep successes for training)
        h5 = trial_dir / "episode.h5"
        if self.delete_h5_on_failure and h5.is_file() and outcome != "success":
            try:
                freed += h5.stat().st_size
            except OSError:
                pass
            if not self.dry_run:
                h5.unlink(missing_ok=True)
            removed.append("episode.h5")
        # 3. Truncate large sidecars (>1MB) — keep first/last lines via trial_index
        for sc in trial_dir.glob("*.jsonl"):
            try:
                sz = sc.stat().st_size
            except OSError:
                continue
            if sz <= 1024 * 1024:
                continue
            freed += sz
            if not self.dry_run:
                sc.write_text(f"# truncated by janitor at {time.time():.0f}; "
                              f"original {sz} bytes pushed to HF\n")
            removed.append(sc.name)
        if not self.dry_run:
            (trial_dir / ".pruned").write_text(json.dumps({
                "ts": time.time(), "freed_b": freed, "removed": removed,
                "outcome": outcome,
            }))
        return {"removed": removed, "freed_b": freed}

    def _process_one(self, trial_dir: Path) -> bool:
        """Advance one trial dir one phase. Returns True on progress."""
        # Phase 1: push (if not already)
        pushed_marker = trial_dir / ".hf_pushed"
        if not pushed_marker.is_file():
            try:
                url = self._hf_push(trial_dir)
            except Exception as exc:
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"push_and_prune: push failed for {trial_dir.name}: {exc}",
                        level="error")
                return False
            ns = os.environ.get("HARNESS_HF_NAMESPACE", "marswhite-bot")
            try:
                spec = json.loads((trial_dir / "trial.json").read_text()).get("spec") or {}
                skill = spec.get("skill") or "unknown"
                exp_id = spec.get("exp_id") or "unknown"
            except Exception:
                skill, exp_id = "unknown", "unknown"
            pushed_marker.write_text(json.dumps({
                "ts": time.time(),
                "commit_url": url,
                "repo_id": f"{ns}/skill-{skill}-episodes",
                "path_in_repo": f"exp-{exp_id}/{trial_dir.name}",
            }))
            if self.ctx.narration is not None:
                self.ctx.narration.say(
                    f"push_and_prune: pushed {trial_dir.name} → {url}")
            # Refresh index with the new HF state
            try:
                from harness import trial_index
                trial_index.write_index(trial_dir)
            except Exception:
                pass
            return True

        # Phase 2: verify
        verified_marker = trial_dir / ".hf_verified"
        if not verified_marker.is_file():
            try:
                pushed_info = json.loads(pushed_marker.read_text())
            except (OSError, json.JSONDecodeError):
                return False
            if self._hf_verify(trial_dir, pushed_info):
                verified_marker.write_text(json.dumps({
                    "ts": time.time(),
                    "commit_url": pushed_info.get("commit_url"),
                }))
                try:
                    from harness import trial_index
                    trial_index.write_index(trial_dir)
                except Exception:
                    pass
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"push_and_prune: verified {trial_dir.name}")
                return True
            return False

        # Phase 3: prune (only if require_confirm + verified)
        if self.require_confirm and not verified_marker.is_file():
            return False
        pruned_marker = trial_dir / ".pruned"
        if pruned_marker.is_file():
            return False
        try:
            d = json.loads((trial_dir / "trial.json").read_text())
            outcome = (d.get("result") or {}).get("outcome", "unknown")
        except (OSError, json.JSONDecodeError):
            outcome = "unknown"
        summary = self._prune(trial_dir, outcome)
        if self.ctx.narration is not None:
            self.ctx.narration.metric(
                "janitor.freed_b", float(summary["freed_b"]))
            self.ctx.narration.say(
                f"push_and_prune: pruned {trial_dir.name} "
                f"freed={summary['freed_b']}B outcome={outcome}")
        return True

    # ---- tick ----------------------------------------------------------

    def update(self) -> pt_common.Status:
        cands = self._candidates()
        if not cands:
            return pt_common.Status.SUCCESS
        any_progress = False
        for td in cands[: self.max_per_tick]:
            try:
                if self._process_one(td):
                    any_progress = True
            except Exception as exc:
                if self.ctx.narration is not None:
                    self.ctx.narration.say(
                        f"push_and_prune: unhandled error on {td.name}: {exc}",
                        level="error")
                return pt_common.Status.FAILURE
        return pt_common.Status.SUCCESS if any_progress or not cands else pt_common.Status.SUCCESS


# ── tick-based Timeout decorator (schema uses ticks; py_trees uses seconds) ─


class TickTimeout(py_trees.decorators.Decorator):
    """Wraps a child; FAILS if the child stays RUNNING longer than N ticks."""

    def __init__(self, name: str, child: py_trees.behaviour.Behaviour, ticks: int):
        super().__init__(name=name, child=child)
        self.budget = int(ticks)
        self._spent = 0

    def initialise(self) -> None:
        self._spent = 0

    def update(self) -> pt_common.Status:
        # The Decorator base class ticks the child on every tick of self.
        status = self.decorated.status
        if status == pt_common.Status.RUNNING:
            self._spent += 1
            if self._spent > self.budget:
                return pt_common.Status.FAILURE
        else:
            self._spent = 0
        return status


# ── compiler ────────────────────────────────────────────────────────────────


def _name_or(spec: dict, default: str) -> str:
    return str(spec.get("name") or default)


def _compile_node(spec: dict, ctx: TickCtx) -> py_trees.behaviour.Behaviour:
    """Build a py_trees node from a (subtree-expanded) JSON spec."""
    t = spec.get("type")
    if t == "sequence":
        return py_trees.composites.Sequence(
            name=_name_or(spec, "sequence"),
            memory=True,
            children=[_compile_node(c, ctx) for c in spec["children"]],
        )
    if t == "selector":
        return py_trees.composites.Selector(
            name=_name_or(spec, "selector"),
            memory=True,
            children=[_compile_node(c, ctx) for c in spec["children"]],
        )
    if t == "parallel":
        policy_str = spec.get("policy", "success_on_all")
        # Accept the short aliases "any" / "all" alongside the canonical
        # success_on_one / success_on_all names. LLM authors and human
        # editors both reach for the short form.
        if policy_str == "any":
            policy_str = "success_on_one"
        elif policy_str == "all":
            policy_str = "success_on_all"
        policy = (pt_common.ParallelPolicy.SuccessOnOne()
                  if policy_str == "success_on_one"
                  else pt_common.ParallelPolicy.SuccessOnAll())
        return py_trees.composites.Parallel(
            name=_name_or(spec, "parallel"),
            policy=policy,
            children=[_compile_node(c, ctx) for c in spec["children"]],
        )
    if t == "retry":
        return py_trees.decorators.Retry(
            name=_name_or(spec, "retry"),
            child=_compile_node(spec["child"], ctx),
            num_failures=int(spec["n"]),
        )
    if t == "inverter":
        return py_trees.decorators.Inverter(
            name=_name_or(spec, "inverter"),
            child=_compile_node(spec["child"], ctx),
        )
    if t == "timeout":
        return TickTimeout(
            name=_name_or(spec, "timeout"),
            child=_compile_node(spec["child"], ctx),
            ticks=int(spec["ticks"]),
        )

    # Leaves
    if t == "always_success":
        return AlwaysSuccess(name=_name_or(spec, "always_success"), ctx=ctx)
    if t == "always_failure":
        return AlwaysFailure(name=_name_or(spec, "always_failure"), ctx=ctx)
    if t == "wait":
        return Wait(name=_name_or(spec, "wait"), ctx=ctx, ticks=spec["ticks"])
    if t == "fake_motion":
        return FakeMotion(
            name=_name_or(spec, "fake_motion"), ctx=ctx,
            succeed_at_attempt=spec["succeed_at_attempt"],
            tick_cost=spec.get("tick_cost", 1),
        )
    if t == "service_check":
        return ServiceCheck(
            name=_name_or(spec, f"service:{spec['service']}"),
            ctx=ctx,
            service=spec["service"],
            pid_file=spec.get("pid_file"),
        )
    if t == "skill":
        return SkillLeaf(
            name=_name_or(spec, f"skill:{spec['skill']}"),
            ctx=ctx, skill=spec["skill"],
            args=spec.get("args"),
            timeout_s=spec.get("timeout_s", 30.0),
        )
    if t == "bus_emit":
        return BusEmit(
            name=_name_or(spec, f"emit:{spec['channel']}"),
            ctx=ctx, channel=spec["channel"], payload=spec["payload"],
        )
    if t == "bus_wait":
        return BusWait(
            name=_name_or(spec, f"wait:{spec['channel']}"),
            ctx=ctx, channel=spec["channel"],
            timeout_ticks=spec.get("timeout_ticks", 600),
            match=spec.get("match"),
        )
    if t == "llm_decision":
        return LLMDecision(
            name=_name_or(spec, "llm_decision"), ctx=ctx,
            prompt=spec["prompt"],
            output_schema_ref=spec.get("output_schema_ref"),
            model=spec.get("model", DEFAULT_REASONING_MODEL),
            cache_key=spec.get("cache_key"),
        )
    if t == "wait_seconds":
        return WaitSeconds(
            name=_name_or(spec, "wait_seconds"),
            ctx=ctx, seconds=spec["seconds"],
        )
    if t == "push_and_prune":
        return PushAndPrune(
            name=_name_or(spec, "push_and_prune"), ctx=ctx,
            min_age_s=spec.get("min_age_s", 3600.0),
            max_per_tick=spec.get("max_per_tick", 8),
            require_confirm=spec.get("require_confirm", True),
            dry_run=spec.get("dry_run", False),
            delete_h5_on_failure=spec.get("delete_h5_on_failure", True),
        )
    if t == "subtree":
        # Subtrees are pre-expanded by _expand_subtrees; if we hit one
        # here the caller forgot to expand first.
        raise ValueError(
            f"subtree at compile time — call _expand_subtrees first "
            f"(path={spec.get('path')!r})")
    raise ValueError(f"unknown node type: {t!r}")


def compile_tree(json_tree: dict, ctx: TickCtx, *,
                 base_dir: Path) -> py_trees.behaviour.Behaviour:
    """Build a runnable py_trees graph from a JSON tree.

    Expands subtree references (resolved against `base_dir`) and
    re-validates the resulting flat tree against the schema before
    compiling. Returns the root behavior.
    """
    err = validate_tree(json_tree)
    if err is not None:
        raise ValueError(f"tree fails schema: {err}")

    expanded_root = _expand_subtrees(json_tree["root"], base_dir, set())
    # Wrap in a synthetic {root: ...} so we can re-validate the expanded form.
    expanded_tree = {"version": json_tree.get("version", 1), "root": expanded_root}
    err = validate_tree(expanded_tree)
    if err is not None:
        raise ValueError(f"expanded tree fails schema: {err}")

    return _compile_node(expanded_root, ctx)


def load_and_compile(path: Path | str, ctx: TickCtx
                     ) -> tuple[dict, py_trees.behaviour.Behaviour]:
    """Convenience: read JSON tree from `path`, compile, return (raw_tree, root).

    Note: `raw_tree` is returned with subtree references already EXPANDED so
    that downstream walkers (tree_uses_llm, tree_bus_wait_channels) see all
    nodes — including those nested behind `subtree` leaves. The unexpanded
    form would silently miss bus_wait nodes inside referenced subtrees,
    which is what was happening before this change.
    """
    p = Path(path)
    raw = json.loads(p.read_text())
    err = validate_tree(raw)
    if err is not None:
        raise ValueError(f"tree fails schema: {err}")
    expanded_root = _expand_subtrees(raw["root"], p.parent, set())
    expanded = {"version": raw.get("version", 1),
                "tree_id": raw.get("tree_id"),
                "description": raw.get("description"),
                "root": expanded_root}
    root = _compile_node(expanded_root, ctx)
    return expanded, root


# ── tree-walk helper (used by runner to decide whether to start the LLM
#    listener — keeps the legacy behavior of behavior-tree-runner) ──────────────────────


def tree_uses_llm(json_tree: dict) -> bool:
    """True if any node in the (post-expansion) tree is an llm_decision."""
    def walk(node: Any) -> bool:
        if not isinstance(node, dict):
            return False
        if node.get("type") == "llm_decision":
            return True
        for v in node.values():
            if isinstance(v, dict) and walk(v):
                return True
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict) and walk(item):
                        return True
        return False
    return walk(json_tree.get("root", {}))


def tree_bus_wait_channels(json_tree: dict) -> set:
    """Set of Redis channels referenced by any bus_wait node in the tree.
    Empty set means no bus_wait nodes; the runner can skip the listener
    entirely. Used by behavior-tree-runner.run_tree() to start the bus listener."""
    channels: set = set()

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("type") == "bus_wait":
            ch = node.get("channel")
            if isinstance(ch, str):
                channels.add(ch)
        for v in node.values():
            if isinstance(v, dict):
                walk(v)
            elif isinstance(v, list):
                for item in v:
                    walk(item)

    walk(json_tree.get("root", {}))
    return channels
