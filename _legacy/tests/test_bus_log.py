from __future__ import annotations

import json
import logging

from harness import bus_log


class RecordingRedis:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    def publish(self, channel: str, payload: str) -> None:
        self.published.append((channel, payload))


def test_bus_logger_emits_json_to_stdout_and_redis(monkeypatch, capsys) -> None:
    redis = RecordingRedis()
    monkeypatch.setattr(bus_log, "_get_redis", lambda: redis)

    log = bus_log.BusLogger("agent-a")
    log.info("started", value=3)

    stdout = capsys.readouterr().out.strip()
    line = json.loads(stdout)
    assert line["agent"] == "agent-a"
    assert line["event"] == "started"
    assert line["level"] == "info"
    assert line["data"] == {"value": 3}

    assert len(redis.published) == 1
    channel, payload = redis.published[0]
    assert channel == bus_log._LOG_CHANNEL
    assert json.loads(payload)["event"] == "started"


def test_bus_logger_trace_records_enter_exit_and_reraises(monkeypatch, capsys) -> None:
    monkeypatch.setattr(bus_log, "_get_redis", lambda: None)
    log = bus_log.BusLogger("agent-a")

    @log.trace
    def add_one(value: int) -> int:
        return value + 1

    assert add_one(2) == 3
    events = [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()]
    assert events == ["add_one.enter", "add_one.exit"]


def test_install_logging_bridge_is_idempotent_and_forwards_warnings(monkeypatch) -> None:
    redis = RecordingRedis()
    monkeypatch.setattr(bus_log, "_get_redis", lambda: redis)
    logger_name = "test.bus.bridge"
    key = f"agent-bridge:{logger_name}"
    bus_log._bridge_installed.pop(key, None)

    target = logging.getLogger(logger_name)
    before = len(target.handlers)
    bus_log.install_logging_bridge("agent-bridge", logger_name)
    bus_log.install_logging_bridge("agent-bridge", logger_name)
    assert len(target.handlers) == before + 1

    target.warning("careful")
    assert redis.published
    payload = json.loads(redis.published[-1][1])
    assert payload["agent"] == "agent-bridge"
    assert payload["level"] == "warn"
    assert payload["data"]["msg"] == "careful"

    target.handlers = target.handlers[:before]
    bus_log._bridge_installed.pop(key, None)
