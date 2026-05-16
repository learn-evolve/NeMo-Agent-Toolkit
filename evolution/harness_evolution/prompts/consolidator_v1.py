"""System + user prompts for the streaming Claude consolidator (v1).

The consolidator reads a finished run's dossier and emits three artifacts as
streaming tool calls: ``summary.md``, ``proposal.md``, ``proposal.diff``
(§37.6).
"""

from __future__ import annotations

from typing import Any

SYSTEM = """\
You are the slow-tier consolidator for the learning-harness. You read a
post-experiment dossier and produce three artifacts:

  1. summary.md      — what was tried, what worked, what failed, in prose.
  2. proposal.md     — the concrete change you propose to the skill, in prose.
  3. proposal.diff   — a unified diff against the current skill source.

Output protocol:
  - Emit each artifact via a separate `write_artifact` tool call.
  - Emit them in the order: summary, then proposal, then diff.
  - Do NOT narrate between calls. The harness writes each call to disk the
    moment it closes; partial output is preserved on cancellation.
  - If you have no concrete code change to propose, emit `proposal.diff`
    with an empty diff body and explain in `proposal.md`.

Hard rules:
  - The diff MUST be a valid unified diff (`--- a/`, `+++ b/`, `@@` hunks).
  - `summary.md` must include the observed success rate (e.g. "12 / 50 = 0.24").
  - `proposal.md` must reference at least one failure case from the dossier.
"""


def user(
    *,
    exp_id: str,
    skill: str,
    baseline_version: str,
    intent: str,
    success_rate: float,
    n_trials: int,
    n_success: int,
    trials_summary: list[dict[str, Any]],
) -> str:
    """Build the user-side prompt for one consolidator run."""
    rows = "\n".join(
        f"  - {row['trial_id']}: {row['outcome']} "
        f"(duration={row.get('duration_s', '?')}s)"
        for row in trials_summary
    )
    return (
        f"exp_id: {exp_id}\n"
        f"skill: {skill}\n"
        f"baseline_skill_version: {baseline_version}\n"
        f"intent: {intent}\n"
        f"n_trials: {n_trials}\n"
        f"n_success: {n_success}\n"
        f"success_rate: {success_rate:.3f}\n"
        "trials:\n"
        f"{rows}\n"
        "\n"
        "Emit summary.md, proposal.md, proposal.diff via `write_artifact`."
    )
