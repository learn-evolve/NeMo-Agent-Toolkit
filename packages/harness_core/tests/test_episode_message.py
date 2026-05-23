"""EpisodeMessage round-trip against the legacy JSON Schema."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from harness_core.contracts.episode_message import EpisodeMessage

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "contracts" / "episode_message.schema.json"


@pytest.fixture
def legacy_schema() -> dict:
    """Named for history; reads the now-canonical contracts/episode_message.schema.json."""
    return json.loads(SCHEMA_PATH.read_text())


def test_plan_request_minimum(legacy_schema):
    msg = EpisodeMessage(
        ts=1716494400.0,
        tier="high",
        agent="high-planner",
        kind="plan.request",
        exp_id="exp_2026-05-22",
        trace_id="abc123",
        payload={"goal": "stack the blocks"},
    )
    raw = msg.model_dump(exclude_none=True)
    Draft202012Validator(legacy_schema).validate(raw)
    assert EpisodeMessage.model_validate(raw) == msg


def test_amend_proposal_with_tokens(legacy_schema):
    msg = EpisodeMessage(
        ts=1716494401.5,
        tier="mid",
        agent="mid-corrector",
        kind="amend.proposal",
        exp_id="exp_2026-05-22",
        trial_id="trial_42",
        trace_id="abc124",
        model="claude-4-sonnet",
        tokens={"input": 1024, "output": 256},
        payload={"op": "adjust_param", "target": "skill:pick", "value": {"grip": 0.8}},
    )
    raw = msg.model_dump(exclude_none=True)
    Draft202012Validator(legacy_schema).validate(raw)


@pytest.mark.parametrize("bad_kind", ["random", "plan.xxx", "Episode.Summary"])
def test_unknown_kind_rejected(bad_kind):
    with pytest.raises(ValueError):
        EpisodeMessage.model_validate(
            {
                "ts": 0.0,
                "tier": "high",
                "agent": "a",
                "kind": bad_kind,
                "exp_id": "x",
                "trace_id": "t",
                "payload": {},
            }
        )
