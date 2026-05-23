"""LogEntry round-trip against the legacy JSON Schema.

If this test breaks, /home/jetson1/skills/* and /home/jetson1/agents/*
producers are about to start failing schema validation. Don't fix the
test — fix the Pydantic model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from harness_core.contracts.log_entry import LogEntry

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "contracts" / "log_entry.schema.json"


@pytest.fixture
def legacy_schema() -> dict:
    """Named for history; reads the now-canonical contracts/log_entry.schema.json."""
    return json.loads(SCHEMA_PATH.read_text())


def test_minimal_required_fields_roundtrip(legacy_schema):
    entry = LogEntry(ts=1716494400.123456, tier="low", agent="low-ingest", event="ingest.start")
    raw = entry.model_dump(exclude_none=True)
    Draft202012Validator(legacy_schema).validate(raw)
    assert LogEntry.model_validate(raw) == entry


def test_full_fields_roundtrip(legacy_schema):
    entry = LogEntry(
        ts=1716494400.123456,
        tier="mid",
        agent="mid-corrector",
        event="plan.amend.applied",
        trial_id="trial_42",
        exp_id="exp_2026-05-22",
        trace_id="0a49e79b3e9845c3a1a4ef41d3022c86",
        data={"target": "skill:pick", "value": {"grip": 0.8}, "rationale": "slip"},
    )
    raw = entry.model_dump(exclude_none=True)
    Draft202012Validator(legacy_schema).validate(raw)
    assert LogEntry.model_validate(raw) == entry


def test_extra_fields_rejected():
    with pytest.raises(ValueError):
        LogEntry.model_validate(
            {
                "ts": 1.0,
                "tier": "low",
                "agent": "x",
                "event": "x",
                "rogue_field": True,
            }
        )


@pytest.mark.parametrize("bad_tier", ["LOW", "Low", "ops", "ultra"])
def test_tier_must_be_lowercase_enum(bad_tier):
    with pytest.raises(ValueError):
        LogEntry.model_validate({"ts": 0.0, "tier": bad_tier, "agent": "a", "event": "e"})


def test_string_ts_rejected_matches_schema():
    """ts must be a float, not ISO 8601 (the legacy schema disagrees with NAT convention)."""
    with pytest.raises(ValueError):
        LogEntry.model_validate({"ts": "2026-05-23T04:00:00", "tier": "low", "agent": "a", "event": "e"})
