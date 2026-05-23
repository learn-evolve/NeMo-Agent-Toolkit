"""Round-trip tests for PlanRequest / PlanResponse / SkillVersion."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from harness_core.contracts.bt import BTRoot
from harness_core.contracts.hf_eval import HFEvalManifest
from harness_core.contracts.plan import PlanRequest, PlanResponse
from harness_core.contracts.skill import SkillVersion

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMAS = REPO_ROOT / "contracts"


def _load(name: str) -> dict:
    return json.loads((SCHEMAS / f"{name}.schema.json").read_text())


def _example_plan_request() -> dict:
    return {
        "exp_id": "exp-001",
        "goal": {
            "intent": "Pick a yellow block",
            "success_criteria": ["block in crate"],
            "constraints": ["max wrist velocity 1.0 rad/s"],
        },
        "available_skills": [
            {"name": "find_target", "version": "v001"},
            {"name": "pick_block"},
        ],
        "n_trials": 3,
        "n_chains_per_trial": 1,
        "diversify": True,
    }


def _example_plan_response() -> dict:
    return {
        "plan_id": "plan-001",
        "exp_id": "exp-001",
        "rationale": "Three perturbations of pick_block.",
        "trials": [
            {
                "trial_id": "exp-001-0001",
                "intent": "Pick a yellow block from default pose.",
                "skill_chain": [
                    {
                        "skill": "find_target",
                        "params": {"name": "yellow block"},
                        "success_criteria": ["target xyz known"],
                        "timeout_s": 30,
                    },
                    {
                        "skill": "pick_block",
                        "params": {"approach_axis": "z"},
                        "success_criteria": ["gripper closed", "object lifted"],
                        "timeout_s": 30,
                    },
                ],
                "rationale": "Cold start, default pose.",
                "timeout_s": 60,
            }
        ],
    }


def _example_skill_version() -> dict:
    return {
        "skill": "pick_block",
        "version": "v003",
        "ts": 1_700_000_000.0,
        "author": {"tier": "high", "agent": "high-skill-author", "model": "gpt-5"},
        "parent_version": "v002",
        "based_on_trials": ["exp-001-0001", "exp-001-0002"],
        "diff_summary": "Approach axis param made tunable.",
        "takeaways": ["Top-down approach fails on tilted surfaces."],
        "rating": {
            "n_trials": 12,
            "n_success": 9,
            "success_rate": 0.75,
            "median_attempt_s": 4.2,
            "notes": "Recover-on-slip helped.",
        },
    }


def _example_bt() -> dict:
    return {
        "version": 1,
        "tree_id": "smoke/root",
        "description": "Minimal smoke behavior tree.",
        "root": {
            "type": "sequence",
            "name": "root",
            "children": [
                {"type": "wait_seconds", "seconds": 0.0},
                {"type": "bus_emit", "channel": "evt.log", "payload": {"msg": "ok"}},
            ],
        },
    }


def _example_hf_eval_manifest() -> dict:
    return {
        "skill": "_skill_eval",
        "ts_iso": "2026-05-23T03:02:26Z",
        "ts_unix": 1_779_506_546,
        "harness_head": None,
        "skills_head": None,
        "prompt_summary": "Smoke eval confirmed dispatch and logging paths.",
        "outcome": "PASS",
        "score": 100,
        "failure_mode": None,
        "scenario_count": 1,
        "bus_msg_count": 12,
        "frame_count": 0,
        "rosbag_clips": [],
        "lessons_record": {
            "trial_id": "smoke-001",
            "ts": "2026-05-23T03:02:26Z",
            "outcome": "PASS",
            "failure_mode": "none",
            "summary": "Smoke pass.",
            "proposal_kind": "none",
            "proposal_name": None,
            "score": 100,
            "model": "codex",
        },
    }


@pytest.mark.parametrize(
    ("name", "example", "model"),
    [
        ("plan_request", _example_plan_request(), PlanRequest),
        ("plan_response", _example_plan_response(), PlanResponse),
        ("skill_version", _example_skill_version(), SkillVersion),
        ("bt", _example_bt(), BTRoot),
        ("hf_eval_manifest", _example_hf_eval_manifest(), HFEvalManifest),
    ],
)
def test_pydantic_validates_against_legacy_schema(name: str, example: dict, model) -> None:
    schema = _load(name)
    jsonschema.validate(example, schema)
    parsed = model.model_validate(example)
    # Most wire schemas omit optional nulls; the HF eval manifest has required
    # nullable git-head/failure fields, so those nulls must round-trip.
    round_trip = parsed.model_dump(
        mode="json",
        exclude_none=(name != "hf_eval_manifest"),
    )
    jsonschema.validate(round_trip, schema)
