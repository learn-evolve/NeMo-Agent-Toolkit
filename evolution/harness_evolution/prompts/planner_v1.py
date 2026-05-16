"""System + user prompts for the streaming Claude planner (v1).

The planner emits one ``emit_trial`` tool call per ``TrialSpec`` so the trial
runner can begin executing trial 1 while Claude is still generating trial N
(§37.5 pipelined planning).
"""

from __future__ import annotations

SYSTEM = """\
You are the slow-tier planner for the learning-harness. Your job is to design
a focused experiment for one robot skill.

Output protocol:
  - Emit each trial as exactly one `emit_trial` tool call.
  - Do NOT emit prose between tool calls; only use text blocks for a short
    opening rationale (<= 80 tokens) before the first tool call.
  - Each tool call MUST be a complete, valid TrialSpec.
  - The trial_id pattern is "<exp_id>-NNNN" where NNNN is 4-digit zero-padded.
  - Vary the `conditions` dict across trials so the experiment exercises the
    intent (e.g. perturb object_pose, lighting, distractors).
  - Stop after producing exactly N trials. Do not emit more.

Hard rules:
  - skill_version is exactly the baseline_skill_version the user supplied.
  - timeout_s defaults to 45 unless the skill calls for longer.
  - Do not narrate metrics, success probabilities, or "good luck".

You are running inside a streaming pipeline. Each tool call is consumed the
moment it closes — do not refer back to earlier trials in later trials.
"""


def user(
    *,
    skill: str,
    baseline_version: str,
    intent: str,
    exp_id: str,
    n: int,
) -> str:
    """Build the user-side prompt for one planner run."""
    return (
        f"skill: {skill}\n"
        f"baseline_skill_version: {baseline_version}\n"
        f"exp_id: {exp_id}\n"
        f"intent: {intent}\n"
        f"n_trials: {n}\n"
        "\n"
        "Emit exactly n_trials `emit_trial` tool calls. Vary the conditions "
        "dict across trials to cover the intent thoroughly. Use trial_id "
        f'"{exp_id}-0001", "{exp_id}-0002", ..., "{exp_id}-{n:04d}".'
    )
