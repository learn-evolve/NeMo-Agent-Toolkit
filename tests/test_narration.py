from __future__ import annotations

import io
import json

import pytest

from harness.narration import Narration, _guess_tier


class RecordingRedis:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    def publish(self, channel: str, payload: str) -> None:
        self.published.append((channel, payload))


def test_guess_tier_uses_runtime_prefixes() -> None:
    assert _guess_tier("low-ingest") == "low"
    assert _guess_tier("mid-corrector") == "mid"
    assert _guess_tier("high-planner") == "high"
    assert _guess_tier("narrator") == "low"


def test_say_and_metric_publish_structured_payloads_and_echo() -> None:
    stream = io.StringIO()
    nar = Narration("low-test", trial_id="trial-1", echo_stream=stream)
    redis = RecordingRedis()
    nar.redis = redis

    nar.say("hello", answer=42)
    nar.metric("latency_ms", "12.5", unit="ms")

    channels = [channel for channel, _ in redis.published]
    assert channels == [
        Narration.TEXT_CHANNEL,
        Narration.EVT_LOG_CHANNEL,
        Narration.NUMERIC_CHANNEL,
        Narration.EVT_LOG_CHANNEL,
    ]

    text_payload = json.loads(redis.published[0][1])
    assert text_payload["from"] == "low-test"
    assert text_payload["text"] == "hello"
    assert text_payload["trial_id"] == "trial-1"
    assert text_payload["answer"] == 42

    metric_payload = json.loads(redis.published[2][1])
    assert metric_payload["channel"] == "latency_ms"
    assert metric_payload["value"] == 12.5
    assert "hello answer=42" in stream.getvalue()
    assert "metric latency_ms=12.5 unit=ms" in stream.getvalue()


def test_step_narrates_success_and_failure() -> None:
    stream = io.StringIO()
    nar = Narration("low-test", echo_stream=stream)
    nar.redis = RecordingRedis()

    with nar.step("work"):
        pass

    with pytest.raises(RuntimeError):
        with nar.step("boom"):
            raise RuntimeError("bad")

    text = stream.getvalue()
    assert "step.begin work" in text
    assert "step.ok work" in text
    assert "step.begin boom" in text
    assert "step.fail boom" in text


def test_validate_reports_validator_result() -> None:
    nar = Narration("low-test", echo=False)
    nar.redis = RecordingRedis()

    def ok_validator():
        return True, "fine"

    def bad_validator():
        return False, "nope"

    assert nar.validate(ok_validator) == (True, "fine")
    assert nar.validate(bad_validator) == (False, "nope")

    evt_payloads = [
        json.loads(payload)
        for channel, payload in nar.redis.published
        if channel == Narration.EVT_LOG_CHANNEL
    ]
    texts = [payload["data"]["text"] for payload in evt_payloads]
    assert "validate.ok_validator ok" in texts
    assert "validate.bad_validator fail" in texts
