"""Schema validation: 10 valid + 10 malformed LogEntry samples."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "harness_logging" / "schema.json"


@pytest.fixture(scope="module")
def validator() -> jsonschema.Draft7Validator:
    """Load + compile the LogEntry schema once."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return jsonschema.Draft7Validator(schema)


# ---------------------------------------------------------------------------
# Ten well-formed LogEntry samples.
# ---------------------------------------------------------------------------
VALID = [
    {
        "ts": "2026-05-16T20:11:03.421Z",
        "level": "info",
        "comp": "trial_runner",
        "event": "trial.start",
        "trial_id": "exp-1-0001",
        "seq": 0,
        "data": {},
    },
    {
        "ts": "2026-05-16T20:11:04.000Z",
        "level": "debug",
        "comp": "reflexive",
        "event": "action.emitted",
        "trial_id": "exp-1-0001",
        "seq": 47,
        "plan_id": "01JCABC",
        "plan_ver": 3,
        "chunk_id": "01JDXYZ",
        "target": {"kind": "joint", "vec": [0.1, 0.2]},
        "safety": {"verdict": "ok"},
        "obs_age_ms": 8,
        "llm_in_flight": False,
        "data": {},
    },
    {
        "ts": "2026-05-16T20:11:05.000Z",
        "level": "warn",
        "comp": "safety",
        "event": "safety.warn",
        "trial_id": "exp-1-0001",
        "seq": 50,
        "data": {"reason": "near_limit"},
    },
    {
        "ts": "2026-05-16T20:11:06.000Z",
        "level": "error",
        "comp": "safety",
        "event": "safety.abort",
        "trial_id": "exp-1-0001",
        "seq": 51,
        "data": {},
    },
    {
        "ts": "2026-05-16T20:11:07.000Z",
        "level": "info",
        "comp": "executor",
        "event": "llm.call",
        "trial_id": "exp-1-0001",
        "seq": 60,
        "data": {"latency_ms": 142},
    },
    {
        "ts": "2026-05-16T20:11:08+00:00",
        "level": "info",
        "comp": "executor",
        "event": "llm.late",
        "trial_id": "exp-1-0001",
        "seq": 61,
        "data": {},
    },
    {
        "ts": "2026-05-16T20:11:09.123Z",
        "level": "info",
        "comp": "trial_runner",
        "event": "trial.success",
        "trial_id": "exp-1-0001",
        "seq": 199,
        "exp_id": "exp-1",
        "data": {"outcome": "success", "duration_s": 4.5},
    },
    {
        "ts": "2026-05-16T20:11:10Z",
        "level": "info",
        "comp": "planner",
        "event": "plan.amend.applied",
        "trial_id": "exp-1-0002",
        "seq": 1,
        "plan_id": "01JCABC",
        "plan_ver": 4,
        "data": {},
    },
    {
        "ts": "2026-05-16T20:11:11.500Z",
        "level": "info",
        "comp": "narrator",
        "event": "narration.text",
        "trial_id": "exp-1-0002",
        "seq": 2,
        "data": {"text": "moving"},
    },
    {
        "ts": "2026-05-16T20:11:12.999Z",
        "level": "info",
        "comp": "voice",
        "event": "voice.say",
        "trial_id": "exp-1-0002",
        "seq": 3,
        "data": {"text": "ready"},
    },
]


# ---------------------------------------------------------------------------
# Ten malformed samples (each violates a different constraint).
# ---------------------------------------------------------------------------
INVALID = [
    # 1: missing required `event`
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "trial_id": "t", "seq": 0, "data": {}},
    # 2: bad ts format
    {"ts": "not-a-time", "level": "info", "comp": "x", "event": "a.b", "trial_id": "t", "seq": 0, "data": {}},
    # 3: bad level enum
    {"ts": "2026-05-16T20:11:03Z", "level": "verbose", "comp": "x", "event": "a.b", "trial_id": "t", "seq": 0, "data": {}},
    # 4: event has no dot
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "event": "noverb", "trial_id": "t", "seq": 0, "data": {}},
    # 5: seq negative
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "event": "a.b", "trial_id": "t", "seq": -1, "data": {}},
    # 6: data is not an object
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "event": "a.b", "trial_id": "t", "seq": 0, "data": "no"},
    # 7: extra top-level field violates additionalProperties=false (§32.6)
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "event": "a.b", "trial_id": "t", "seq": 0, "data": {}, "rogue": 1},
    # 8: empty comp
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "", "event": "a.b", "trial_id": "t", "seq": 0, "data": {}},
    # 9: empty trial_id
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "event": "a.b", "trial_id": "", "seq": 0, "data": {}},
    # 10: plan_ver negative
    {"ts": "2026-05-16T20:11:03Z", "level": "info", "comp": "x", "event": "a.b", "trial_id": "t", "seq": 0, "plan_ver": -2, "data": {}},
]


@pytest.mark.parametrize("entry", VALID)
def test_valid_entries_pass(validator: jsonschema.Draft7Validator, entry: dict) -> None:
    """Each of the 10 well-formed entries validates cleanly."""
    errors = list(validator.iter_errors(entry))
    assert not errors, f"unexpected errors: {[e.message for e in errors]}"


@pytest.mark.parametrize("entry", INVALID)
def test_invalid_entries_fail(validator: jsonschema.Draft7Validator, entry: dict) -> None:
    """Each of the 10 malformed entries fails validation."""
    errors = list(validator.iter_errors(entry))
    assert errors, f"expected at least one error for {entry!r}"


def test_counts() -> None:
    """Sanity check: exactly 10 valid and 10 invalid samples."""
    assert len(VALID) == 10
    assert len(INVALID) == 10
