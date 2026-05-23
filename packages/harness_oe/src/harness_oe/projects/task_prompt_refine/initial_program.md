<!--
  initial_program.md — seed template for `harness oe run task_prompt_refine`.

  PURPOSE
  -------
  Convert a raw verbal task prompt (e.g. "find a yellow block") into a
  *structured plan document* the BT planner can consume. The wrapper skill
  (`~/skills/prompt_refine`) clones this seed for each invocation and writes
  the operator's raw prompt under "## Raw prompt" before running OE. Two
  iterations of OE plus the configured model expand the remaining sections.

  REQUIRED SECTIONS (evaluator.py enforces presence)
  --------------------------------------------------
    - ## Raw prompt
    - ## Refined goal
    - ## Subgoals
    - ## Success criteria
    - ## Likely failure modes
    - ## Tool plan

  TOOL VOCABULARY (evaluator.py rewards real names, penalizes fictional ones)
  --------------------------------------------------------------------------
    arm_move_to_xyz, base_explore, sampling_controller, inspect_scene,
    observe, reset, task_supervisor, brain_harness_bridge, perception_bridge,
    seg_localize_track_node

  CONSTRAINTS
  -----------
    * 200..3000 characters total (compact; planner-consumable).
    * Do NOT leave angle-bracket <placeholders> behind.
    * Every "## Tool plan" bullet must name at least one tool from the
      vocabulary above.
-->

# Task prompt refinement

## Raw prompt

The wrapper skill rewrites this line with the operator's verbatim prompt.

## Refined goal

One-sentence restatement of what success looks like, in robot terms (color,
shape, location, end state). Resolve any ambiguity the operator left implicit.

## Subgoals

1. Perceive: locate the target in the scene (which camera, which class).
2. Approach: position the base / arm so the target is reachable.
3. Act: execute the primary action (grasp / place / look / report).
4. Verify: confirm success before declaring done.

## Success criteria

- Objective, machine-checkable predicates (e.g. "target class present in
  obs.vision.eye_left", "end-effector within 5cm of detection xyz",
  "inspect_scene returns verdict=success").
- Each criterion names which observation channel or tool verifies it.

## Likely failure modes

- Perception miss: target class not detected within N seconds.
- Reach miss: planner reports no IK solution / motion stalled.
- Verification miss: inspect_scene returns verdict=failure or ambiguous.
- For each, a one-line recovery hint (back up, refocus, re-observe).

## Tool plan

- Step 1: call `observe` to capture current vision and proprioception state.
- Step 2: use `inspect_scene` to verify target visibility and estimate whether
  the requested outcome is already satisfied.
- Step 3: route the refined goal through `brain_harness_bridge` and `task_supervisor`
  so continuous planners can select `base_explore`, `sampling_controller`, or
  `arm_move_to_xyz` as needed.
- Step 4: call `inspect_scene` again before reporting success.
