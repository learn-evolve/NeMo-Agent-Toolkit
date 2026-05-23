"""Tests for structured logging + context binding."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from harness_core.logging import bind_context, configure_logging, get_logger


def test_configure_logging_creates_rotating_file(tmp_path: Path) -> None:
    log_path = configure_logging(process="unit", log_dir=tmp_path, level="DEBUG", console=False)
    log = get_logger("harness_core.tests.unit")
    log.info("hello", request_id="abc-123")

    for h in logging.getLogger().handlers:
        try:
            h.flush()
        except Exception:
            pass

    assert log_path.exists()
    contents = log_path.read_text().strip().splitlines()
    assert contents
    record = json.loads(contents[-1])
    assert record["event"] == "hello"
    assert record["request_id"] == "abc-123"
    assert record["level"] == "info"
    assert isinstance(record["ts"], (int, float))


def test_bind_context_adds_trial_and_agent(tmp_path: Path) -> None:
    log_path = configure_logging(process="ctx", log_dir=tmp_path, level="DEBUG", console=False)
    log = get_logger("harness_core.tests.ctx")

    with bind_context(trial_id="t-001", agent_name="planner", span_id="s-9"):
        log.info("ctx_event")
    log.info("outside_event")

    for h in logging.getLogger().handlers:
        try:
            h.flush()
        except Exception:
            pass

    records = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
    inside = [r for r in records if r.get("event") == "ctx_event"][-1]
    outside = [r for r in records if r.get("event") == "outside_event"][-1]
    assert inside["trial_id"] == "t-001"
    assert inside["agent_name"] == "planner"
    assert inside["span_id"] == "s-9"
    assert "trial_id" not in outside
