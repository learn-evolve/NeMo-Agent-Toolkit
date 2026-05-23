# Modular BT/Skill Planner Seed

## Goal

Pick up all visible colored blocks and place them in the crate. The plan must
be represented as a behavior tree plus, only where needed, small reusable skill
specs.

## Existing Context To Inspect

- `/home/jetson1/skills`: existing executable skill modules and `SKILL.md`
  contracts. Prefer these over new code.
- `/home/jetson1/agents`: high/mid agents, including high-planner,
  high-skill-author, mid-corrector, and postmortem.
- `/home/jetson1/innate-os`: ROS packages, perception topics, brain bridge,
  and sampling-controller/arm stack.
- `/home/jetson1/.learning-harness/contracts`: routes, events, BT schema,
  eval manifests, and promotion policy.

## Modularity Rules

1. Compose existing skills first.
2. If a missing capability is needed, define a small reusable skill with one
   clear contract rather than adding complexity to a large task skill.
3. Keep perception, geometry, planning, actuation, and verification as separate
   leaves where possible.
4. Every leaf should publish enough bus evidence for `_skill_eval`,
   high-postmortem, and mid-corrector to judge it.

## Perception Pipeline

The preferred perception path is:

1. Capture image.
2. Segment candidate block masks.
3. Project mask pixels to depth/3D points.
4. Choose a grasp pose and approach path.
5. Publish the arm/base goal.
6. Verify object moved to crate with perception again.

Use existing detection streams when available:

- `/perception/left/detections_3d`
- `/perception/eyes/detections_3d_vlm`
- wrist image/detection topics for close verification

## Behavior Tree Draft

```json
{
  "tree_id": "pick_all_blocks_to_crate_modular",
  "root": {
    "type": "sequence",
    "name": "pick_all_blocks_root",
    "children": [
      {
        "type": "skill",
        "name": "ensure_arm_stack",
        "skill": "launch_arm_stack",
        "args": [],
        "timeout_s": 45.0
      },
      {
        "type": "skill",
        "name": "observe_scene",
        "skill": "observe",
        "args": [],
        "timeout_s": 120.0
      },
      {
        "type": "skill",
        "name": "pick_all_blocks_sampling_controller",
        "skill": "pick-all-blocks",
        "args": [
          "--colors",
          "yellow,red,blue,green,orange",
          "--max-picks",
          "5"
        ],
        "timeout_s": 300.0
      },
      {
        "type": "skill",
        "name": "verify_crate",
        "skill": "inspect_scene",
        "args": [
          "--mode",
          "scene",
          "--target",
          "crate with blocks",
          "--task",
          "verify all visible colored blocks are in the crate"
        ],
        "timeout_s": 180.0
      }
    ]
  }
}
```

## Optional Small Skill Specs

- `segment_block_masks`: image in, per-color masks out. No arm motion.
- `mask_depth_to_grasp`: mask + depth in, base_link grasp pose candidates out.
- `verify_blocks_in_crate`: image/detections in, success verdict out.

These should be separate because each can be evaluated independently and reused
by tasks beyond block pickup.

## Eval Plan

Run `_skill_eval` while the target skill is active or immediately after a
bounded scenario. Keep capture windows short and low frequency:

```bash
uv run harness skill-eval run pick-all-blocks \
  --max-window-s 120 \
  --max-dispatch-s 240 \
  --no-llm
```

Quality signals:

- Did the skill publish `ctl.task.set` with color/task focus?
- Did it publish `/arm_goal` through ROS without crashing?
- Did it emit stdout JSON for each attempted pick?
- Did controller completion arrive on `ctl.task.complete`?
- Did fallback perception time out, and if so, which stage failed?

## Failure Modes

- Detection exists but controller never publishes `ctl.task.complete`.
- TF fails from camera frame to `base_link`.
- VLM/inspect fallback times out.
- Target is outside reach bounds.
- Too much observation traffic is mirrored into narration instead of stored
  only in log-stream/eval artifacts.
