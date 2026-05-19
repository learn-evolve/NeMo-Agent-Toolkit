<!--
  initial_program.md — OE seed-2 for per_attempt_v2.

  This project converts (refined_prompt, explore_telemetry) into an
  executable plan for the continuous planner. The seed below is the
  starting point; OpenEvolve will iteratively rewrite it, scored by
  evaluator.py.

  Inputs (placed by the calling skill plan_synth at
  ~/.learning-harness/oe-skills/task_plan_synth/context/):
    - refined_prompt.json — output of OE seed-1 (prompt_refine)
        {"raw": "...", "refined": "...", "subgoals": [...], "success": "..."}
    - explore_telemetry.json — recent obs.proprio + obs.vision tail
        {"window_s": 8.0, "proprio": [...], "vision": {...}, "base_explore": {...}}

  Output: a markdown plan document with the sections required below.
  The plan must be parsable into a ctl.task.set payload by plan_synth's
  skill.py — it extracts the "## Resolved prompt" line and any
  optional crate / color hints. Keep it short and concrete.
-->

# Task Plan (seed)

## Resolved prompt

`<one-line, imperative, e.g. "Find a yellow block and pick it up.">`

## Why this plan (5 lines max)

- Operator said: `<raw prompt>`
- Refined to: `<refined prompt>`
- Explore telemetry shows: `<one line: detections seen, distance, base state>`
- Selected approach: `<one line>`
- Expected success criteria: `<one line, must match inspect_scene mode>`

## Step list

1. `<sub-skill or ctl.goal.override-style step>`
2. `<…>`
3. `<…>`

## Failure modes & abort criteria

- `<symptom>` → `<action>` (e.g. "stuck >5s on same target" → "ctl.voice.feedback verdict=abandon")

## Hints for the continuous planner

```yaml
ctl.task.set:
  prompt: "<final prompt to send>"
  color: "<color or null>"
  shape: "<shape or null>"
  meta:
    source: plan_synth
    confidence: 0.8
```
