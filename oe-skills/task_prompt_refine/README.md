# task_prompt_refine — per-prompt structured plan expansion

Implements the convention documented in
`~/.learning-harness/docs/CONVENTIONS.md` ("Prompt refinement via
`oe-skills`"). Every verbal task prompt should pass through this project
before the BT executes it, so the planner gets sub-goals, success
criteria, expected failure modes, and a tool plan — not just a raw string.

## How it's used

Driven by the wrapper skill `~/skills/prompt_refine/skill.py`. The wrapper
clones this directory into a per-invocation working copy (e.g.
`~/.learning-harness/oe-skills/prompt_refine_<id>/`), writes the raw
prompt into the cloned `initial_program.md` under the `## Raw prompt`
header, then runs:

```sh
harness oe run prompt_refine_<id> --iterations 2 --no-shim
```

Best output lands at
`~/.learning-harness/runs/oe/prompt_refine_<id>/<ts>/best/best_program.md`
and is published as `ctl.task.refined` on Redis.

## Manual smoke test

```sh
# 1. Make sure the Claude shim is up
harness claude-shim up

# 2. Fill in a raw prompt and run two iterations
sed -i 's|<the wrapper skill rewrites this line.*|find a yellow block|' \
  ~/.learning-harness/oe-skills/task_prompt_refine/initial_program.md
harness oe run task_prompt_refine --iterations 2

# 3. Inspect the best plan
cat ~/.learning-harness/runs/oe/task_prompt_refine/<latest>/best/best_program.md
```

## Rubric

| dimension       | what it checks                                              |
| --------------- | ----------------------------------------------------------- |
| sections        | All six headings present (Raw prompt..Tool plan)            |
| tools           | Real tool names only; each Tool-plan bullet names a tool    |
| length          | Total chars in [200, 3000]                                  |
| no_placeholders | No remaining `<angle-bracket>` placeholders                 |

Hard zero on `combined_score` if placeholders remain — an unfilled
template is unusable downstream.

## Tool vocabulary

`arm_move_to_xyz`, `base_explore`, `sampling_controller`, `inspect_scene`,
`observe`, `reset`, `task_supervisor`, `goal_router`,
`perception_bridge`, `seg_localize_track_node`.
