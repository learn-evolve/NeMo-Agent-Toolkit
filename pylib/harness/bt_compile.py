"""BT compiler for behavior-tree-runner's py_trees backend."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import py_trees
from py_trees import common as pt_common


@dataclass
class TickCtx:
    narration: Any
    redis: Any
    blackboard: dict[str, Any]
    skills_root: Path
    harness_root: Path


def validate_tree(tree: dict[str, Any]) -> str | None:
    if not isinstance(tree, dict):
        return "tree must be an object"
    if "root" not in tree:
        return "tree missing root"
    if not isinstance(tree["root"], dict):
        return "root must be an object"
    return None


def tree_uses_llm(tree: dict[str, Any]) -> bool:
    return "llm_decision" in repr(tree)


def tree_bus_wait_channels(tree: dict[str, Any]) -> set[str]:
    channels: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            channel = node.get("channel")
            if node.get("type") == "bus_wait" and isinstance(channel, str):
                channels.add(channel)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(tree)
    return channels


def _name(node: dict[str, Any], fallback: str) -> str:
    return str(node.get("name") or fallback)


def _emit(ctx: TickCtx, channel: str, payload: dict[str, Any]) -> bool:
    if ctx.redis is None:
        return False
    body = dict(payload)
    body.setdefault("ts", time.time())
    raw = json.dumps(body, separators=(",", ":"))
    ctx.redis.publish(channel, raw)
    try:
        ctx.redis.set(f"{channel}:last", raw, ex=3600)
    except Exception:
        pass
    return True


def _parse_json(data: Any) -> Any:
    if isinstance(data, (bytes, bytearray)):
        data = data.decode("utf-8", errors="replace")
    if isinstance(data, str):
        try:
            return json.loads(data)
        except json.JSONDecodeError:
            return data
    return data


def _match(payload: Any, match: dict[str, Any] | None) -> bool:
    if not match:
        return True
    if not isinstance(payload, dict):
        return False
    return all(payload.get(k) == v for k, v in match.items())


class StaticStatus(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, status: pt_common.Status) -> None:
        super().__init__(name)
        self._status = status

    def update(self) -> pt_common.Status:
        return self._status


class WaitTicks(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, ticks: int) -> None:
        super().__init__(name)
        self.ticks = max(1, int(ticks))
        self.count = 0

    def initialise(self) -> None:
        self.count = 0

    def update(self) -> pt_common.Status:
        self.count += 1
        return pt_common.Status.SUCCESS if self.count >= self.ticks else pt_common.Status.RUNNING


class WaitSeconds(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, seconds: float) -> None:
        super().__init__(name)
        self.seconds = max(0.0, float(seconds))
        self.deadline = 0.0

    def initialise(self) -> None:
        self.deadline = time.monotonic() + self.seconds

    def update(self) -> pt_common.Status:
        return pt_common.Status.SUCCESS if time.monotonic() >= self.deadline else pt_common.Status.RUNNING


class BusEmit(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, ctx: TickCtx, channel: str, payload: dict[str, Any]) -> None:
        super().__init__(name)
        self.ctx = ctx
        self.channel = channel
        self.payload = payload
        self.done = False

    def initialise(self) -> None:
        self.done = False

    def update(self) -> pt_common.Status:
        if not self.done:
            try:
                _emit(self.ctx, self.channel, self.payload)
                self.ctx.narration.say(f"bt bus_emit {self.channel} leaf={self.name}")
            except Exception as exc:
                self.ctx.narration.say(f"bt bus_emit failed {self.channel}: {exc!r}", level="error")
                return pt_common.Status.FAILURE
            self.done = True
        return pt_common.Status.SUCCESS


class BusWait(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, ctx: TickCtx, channel: str, timeout_ticks: int, match: dict[str, Any] | None) -> None:
        super().__init__(name)
        self.ctx = ctx
        self.channel = channel
        self.timeout_ticks = max(1, int(timeout_ticks))
        self.match = match
        self.qkey = f"bus_wait:{uuid.uuid4()}"
        self.count = 0

    def initialise(self) -> None:
        self.count = 0
        self.ctx.blackboard[self.qkey] = []
        subs = self.ctx.blackboard.setdefault("bus_wait_subs", {}).setdefault(self.channel, [])
        subs.append((self.name, self.qkey))
        if self.ctx.redis is not None:
            try:
                cached = self.ctx.redis.get(f"{self.channel}:last")
                if cached is not None:
                    self.ctx.blackboard[self.qkey].append(cached)
            except Exception:
                pass

    def terminate(self, new_status: pt_common.Status) -> None:
        subs = self.ctx.blackboard.get("bus_wait_subs", {}).get(self.channel, [])
        self.ctx.blackboard.get("bus_wait_subs", {})[self.channel] = [
            item for item in subs if item[1] != self.qkey
        ]

    def update(self) -> pt_common.Status:
        q = self.ctx.blackboard.get(self.qkey, [])
        while q:
            payload = _parse_json(q.pop(0))
            if _match(payload, self.match):
                self.ctx.blackboard[f"{self.name}:payload"] = payload
                return pt_common.Status.SUCCESS
        self.count += 1
        if self.count >= self.timeout_ticks:
            return pt_common.Status.FAILURE
        return pt_common.Status.RUNNING


class ServiceCheck(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, ctx: TickCtx, service: str, pid_file: str | None) -> None:
        super().__init__(name)
        self.ctx = ctx
        self.service = service
        self.pid_file = Path(pid_file).expanduser() if pid_file else None

    def update(self) -> pt_common.Status:
        paths = [self.pid_file] if self.pid_file else [
            self.ctx.harness_root / "state" / "agents" / "continuous" / f"{self.service}.pid",
            self.ctx.harness_root / "state" / "agents" / f"{self.service}.pid",
        ]
        for path in [p for p in paths if p is not None]:
            try:
                pid = int(path.read_text(encoding="utf-8").strip())
                stat = (Path("/proc") / str(pid) / "stat").read_text(encoding="utf-8", errors="replace").split()
                if len(stat) > 2 and stat[2] != "Z":
                    os.kill(pid, 0)
                    return pt_common.Status.SUCCESS
            except Exception:
                continue
        return pt_common.Status.FAILURE


class SkillLeaf(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, ctx: TickCtx, skill: str, args: list[str], timeout_s: float) -> None:
        super().__init__(name)
        self.ctx = ctx
        self.skill = skill
        self.args = [str(a) for a in args]
        self.timeout_s = float(timeout_s)
        self.proc: subprocess.Popen[str] | None = None
        self.deadline = 0.0

    def initialise(self) -> None:
        if self.skill == "harness":
            argv = [str(self.ctx.harness_root / "bin" / "harness"), *self.args]
        else:
            script = self.ctx.skills_root / self.skill / "skill.py"
            python = sys.executable
            try:
                source = script.read_text(encoding="utf-8", errors="replace")
                if "import rclpy" in source or "from rclpy" in source:
                    python = "/usr/bin/python3"
            except OSError:
                pass
            argv = [python, str(script), *self.args]
        env = {
            **os.environ,
            "HARNESS_ROOT": str(self.ctx.harness_root),
            "HARNESS_SKILLS_ROOT": str(self.ctx.skills_root),
            "PYTHONPATH": f"{self.ctx.harness_root / 'pylib'}:{os.environ.get('PYTHONPATH', '')}",
        }
        self.proc = subprocess.Popen(
            argv,
            cwd=str(self.ctx.harness_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.deadline = time.monotonic() + self.timeout_s

    def terminate(self, new_status: pt_common.Status) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGINT)
            except Exception:
                self.proc.terminate()

    def update(self) -> pt_common.Status:
        if self.proc is None:
            return pt_common.Status.FAILURE
        rc = self.proc.poll()
        if rc is None:
            if time.monotonic() > self.deadline:
                try:
                    os.killpg(self.proc.pid, signal.SIGINT)
                except Exception:
                    self.proc.terminate()
                return pt_common.Status.FAILURE
            return pt_common.Status.RUNNING
        out = ""
        try:
            if self.proc.stdout is not None:
                out = self.proc.stdout.read()[-2000:]
        except Exception:
            pass
        if out:
            self.ctx.narration.say(f"skill {self.skill} output: {out.strip()}")
        return pt_common.Status.SUCCESS if rc == 0 else pt_common.Status.FAILURE


class Retry(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, child: py_trees.behaviour.Behaviour, attempts: int) -> None:
        super().__init__(name)
        self.children = [child]
        child.parent = self
        self.attempts = max(1, int(attempts))
        self.failures = 0

    def initialise(self) -> None:
        self.failures = 0

    def update(self) -> pt_common.Status:
        child = self.children[0]
        child.tick_once()
        if child.status == pt_common.Status.SUCCESS:
            return pt_common.Status.SUCCESS
        if child.status == pt_common.Status.RUNNING:
            return pt_common.Status.RUNNING
        self.failures += 1
        child.stop(pt_common.Status.INVALID)
        return pt_common.Status.FAILURE if self.failures >= self.attempts else pt_common.Status.RUNNING


class TimeoutTicks(py_trees.behaviour.Behaviour):
    def __init__(self, name: str, child: py_trees.behaviour.Behaviour, ticks: int) -> None:
        super().__init__(name)
        self.children = [child]
        child.parent = self
        self.ticks = max(1, int(ticks))
        self.count = 0

    def initialise(self) -> None:
        self.count = 0

    def update(self) -> pt_common.Status:
        self.children[0].tick_once()
        if self.children[0].status != pt_common.Status.RUNNING:
            return self.children[0].status
        self.count += 1
        if self.count >= self.ticks:
            self.children[0].stop(pt_common.Status.INVALID)
            return pt_common.Status.FAILURE
        return pt_common.Status.RUNNING


class PushAndPrune(py_trees.behaviour.Behaviour):
    def __init__(self, name: str) -> None:
        super().__init__(name)

    def update(self) -> pt_common.Status:
        return pt_common.Status.SUCCESS


def _compile_node(node: dict[str, Any], ctx: TickCtx, base_dir: Path, stack: tuple[Path, ...]) -> py_trees.behaviour.Behaviour:
    typ = node.get("type")
    name = _name(node, str(typ))
    if typ == "sequence":
        return py_trees.composites.Sequence(
            name=name,
            memory=True,
            children=[_compile_node(ch, ctx, base_dir, stack) for ch in node.get("children", [])],
        )
    if typ == "selector":
        return py_trees.composites.Selector(
            name=name,
            memory=True,
            children=[_compile_node(ch, ctx, base_dir, stack) for ch in node.get("children", [])],
        )
    if typ == "parallel":
        policy_name = node.get("policy", "success_on_all")
        policy = (
            py_trees.common.ParallelPolicy.SuccessOnOne()
            if policy_name in ("success_on_one", "any")
            else py_trees.common.ParallelPolicy.SuccessOnAll(synchronise=False)
        )
        return py_trees.composites.Parallel(
            name=name,
            policy=policy,
            children=[_compile_node(ch, ctx, base_dir, stack) for ch in node.get("children", [])],
        )
    if typ == "retry":
        return Retry(name, _compile_node(node["child"], ctx, base_dir, stack), int(node["n"]))
    if typ == "inverter":
        return py_trees.decorators.Inverter(name=name, child=_compile_node(node["child"], ctx, base_dir, stack))
    if typ == "timeout":
        return TimeoutTicks(name, _compile_node(node["child"], ctx, base_dir, stack), int(node["ticks"]))
    if typ == "always_success":
        return StaticStatus(name, pt_common.Status.SUCCESS)
    if typ == "always_failure":
        return StaticStatus(name, pt_common.Status.FAILURE)
    if typ == "wait":
        return WaitTicks(name, int(node["ticks"]))
    if typ == "wait_seconds":
        return WaitSeconds(name, float(node["seconds"]))
    if typ == "bus_emit":
        return BusEmit(name, ctx, str(node["channel"]), dict(node.get("payload") or {}))
    if typ == "bus_wait":
        return BusWait(name, ctx, str(node["channel"]), int(node.get("timeout_ticks", 600)), node.get("match"))
    if typ == "service_check":
        return ServiceCheck(name, ctx, str(node["service"]), node.get("pid_file"))
    if typ == "skill":
        return SkillLeaf(name, ctx, str(node["skill"]), list(node.get("args") or []), float(node.get("timeout_s", 30.0)))
    if typ == "subtree":
        path = (base_dir / str(node["path"])).resolve()
        if path in stack:
            raise ValueError(f"subtree cycle: {path}")
        tree = json.loads(path.read_text(encoding="utf-8"))
        err = validate_tree(tree)
        if err is not None:
            raise ValueError(f"{path}: {err}")
        return _compile_node(tree["root"], ctx, path.parent, (*stack, path))
    if typ == "fake_motion":
        key = f"fake_motion:{name}:attempts"
        ctx.blackboard[key] = ctx.blackboard.get(key, 0) + 1
        want = int(node.get("succeed_at_attempt", 1))
        return StaticStatus(name, pt_common.Status.SUCCESS if ctx.blackboard[key] >= want else pt_common.Status.FAILURE)
    if typ == "push_and_prune":
        return PushAndPrune(name)
    raise ValueError(f"unknown BT node type: {typ}")


def load_and_compile(tree_path: Path, ctx: TickCtx) -> tuple[dict[str, Any], py_trees.behaviour.Behaviour]:
    path = Path(tree_path).resolve()
    tree = json.loads(path.read_text(encoding="utf-8"))
    err = validate_tree(tree)
    if err is not None:
        raise ValueError(err)
    root = _compile_node(tree["root"], ctx, path.parent, (path,))
    return tree, root
