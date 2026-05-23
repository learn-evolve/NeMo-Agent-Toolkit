from __future__ import annotations

import json
import os

from py_trees.common import Status

from harness.bt_compile import (
    BusEmit,
    BusWait,
    FakeMotion,
    LLMDecision,
    ServiceCheck,
    TickCtx,
    Wait,
    load_and_compile,
)


class RecordingRedis:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    def publish(self, channel: str, payload: str) -> None:
        self.published.append((channel, payload))


class RecordingNarration:
    def __init__(self) -> None:
        self.lines: list[tuple[str, dict]] = []

    def say(self, text: str, **fields) -> None:
        self.lines.append((text, fields))


def test_wait_and_fake_motion_tick_transitions() -> None:
    ctx = TickCtx()

    wait = Wait("wait", ctx, ticks=2)
    wait.initialise()
    assert wait.update() == Status.RUNNING
    assert wait.update() == Status.SUCCESS

    motion = FakeMotion("move", ctx, succeed_at_attempt=2, tick_cost=2)
    motion.initialise()
    assert motion.update() == Status.RUNNING
    assert motion.update() == Status.FAILURE
    assert motion.update() == Status.RUNNING
    assert motion.update() == Status.SUCCESS


def test_service_check_uses_explicit_pid_file(tmp_path) -> None:
    pid_file = tmp_path / "service.pid"
    pid_file.write_text(str(os.getpid()))
    assert ServiceCheck("svc", TickCtx(), "svc", str(pid_file)).update() == Status.SUCCESS

    pid_file.write_text("999999999")
    narration = RecordingNarration()
    assert ServiceCheck("svc", TickCtx(narration=narration), "svc", str(pid_file)).update() == Status.FAILURE
    assert "not running" in narration.lines[-1][0]


def test_bus_emit_and_wait_use_json_payloads() -> None:
    redis = RecordingRedis()
    ctx = TickCtx(redis=redis)

    assert BusEmit("emit", ctx, "ctl.test", {"a": 1}).update() == Status.SUCCESS
    assert redis.published == [("ctl.test", '{"a":1}')]

    wait = BusWait("wait", ctx, "ctl.done", timeout_ticks=2, match={"focus": "red"})
    wait.initialise()
    ctx.blackboard[wait._queue_key].append(json.dumps({"focus": "blue"}))
    assert wait.update() == Status.RUNNING
    ctx.blackboard[wait._queue_key].append(json.dumps({"focus": "red"}))
    assert wait.update() == Status.SUCCESS


def test_trial_bus_emit_injects_trial_id_for_later_leaves() -> None:
    redis = RecordingRedis()
    ctx = TickCtx(redis=redis)

    assert BusEmit("start", ctx, "ctl.trial.start", {"exp_id": "bt"}).update() == Status.SUCCESS
    start_payload = json.loads(redis.published[-1][1])
    assert start_payload["trial_id"].startswith("trial-")
    assert ctx.blackboard["_trial_id"] == start_payload["trial_id"]

    assert BusEmit("stop", ctx, "ctl.trial.stop", {"outcome": "success"}).update() == Status.SUCCESS
    stop_payload = json.loads(redis.published[-1][1])
    assert stop_payload["trial_id"] == start_payload["trial_id"]
    assert stop_payload["exp_id"] == "bt"


def test_bus_wait_times_out_when_no_message_matches() -> None:
    ctx = TickCtx()
    wait = BusWait("wait", ctx, "ctl.done", timeout_ticks=1)
    wait.initialise()
    assert wait.update() == Status.FAILURE


def test_llm_decision_stubs_without_live_listener() -> None:
    ctx = TickCtx()
    leaf = LLMDecision("decide", ctx, "choose", cache_key="choice")
    leaf.initialise()

    assert leaf.update() == Status.RUNNING
    assert leaf.update() == Status.SUCCESS
    assert ctx.blackboard["llm_decisions"]["choice"]["stub"] is True


def test_load_and_compile_detects_subtree_cycles(tmp_path, monkeypatch) -> None:
    schema = {
        "type": "object",
        "required": ["root"],
        "properties": {"root": {"type": "object"}},
    }
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    (contracts / "bt.schema.json").write_text(json.dumps(schema))
    monkeypatch.setattr("harness.bt_compile._SCHEMA_CACHE", None)
    monkeypatch.setattr("harness.bt_compile._schema_path", lambda: contracts / "bt.schema.json")

    tree = tmp_path / "tree.json"
    tree.write_text(
        json.dumps(
            {
                "root": {
                    "name": "self",
                    "type": "subtree",
                    "path": "tree.json",
                }
            }
        )
    )

    try:
        load_and_compile(tree, TickCtx(harness_root=tmp_path))
    except ValueError as exc:
        assert "subtree cycle detected" in str(exc)
    else:
        raise AssertionError("expected subtree cycle failure")
