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

Find the requested target object, approach until it is reachable, and verify
the result with `inspect_scene`.

## Why this plan (5 lines max)

- Operator said: the latest verbal task captured by prompt_refine.
- Refined to: a concrete object, location, and desired end state.
- Explore telemetry shows: recent detections, distance estimate, and base state.
- Selected approach: observe, explore if needed, then issue a task command.
- Expected success criteria: `inspect_scene` reports success for the task mode.

## Step list

1. Publish `ctl.task.set` with the resolved prompt and confidence metadata.
2. If the target is not visible, publish `ctl.goal.override` for
   `base_explore` to scan nearby viewpoints.
3. Wait for task progress, then run `inspect_scene` to verify the outcome.

## Failure modes & abort criteria

- No target visible after exploration -> publish `ctl.voice.feedback` with
  verdict `abandon` and request a clearer operator prompt.
- `inspect_scene` reports failure -> re-emit `ctl.task.set` once with a
  narrower target description.

## Hints for the continuous planner

```yaml
ctl.task.set:
  prompt: "Find the requested target object and verify success."
  color: null
  shape: null
  meta:
    source: plan_synth
    confidence: 0.8
```
