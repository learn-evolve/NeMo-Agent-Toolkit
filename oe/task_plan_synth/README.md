# task_plan_synth — OE seed-2 for per_attempt_v2

Invoked by `~/skills/plan_synth/skill.py` during the second phase of
the per-attempt loop (`subtrees/per_attempt_v2.json`). Takes
`(refined_prompt, explore_telemetry)` and produces a short executable
plan document the continuous planner can run NOW.

## Quick start

```sh
# manual invocation
harness oe run task_plan_synth --iterations 2

# in production, plan_synth's skill.py drops the inputs into context/
# and shells out to `harness oe run task_plan_synth`.
```

## Layout

- `initial_program.md` — seed plan template (the model rewrites each iteration)
- `evaluator.py` — `evaluate(path) -> dict[str, float]`; `combined_score`
  is the mean of the rubric dims (sections, tokens, length, resolved
  prompt presence, step count, fenced blocks)
- `config.yaml` — points at `http://127.0.0.1:11435/v1` (the LLM shim);
  low max_iterations because we want fast-to-execute, not perfect.
- `context/` — per-invocation inputs dropped by `plan_synth`:
  - `refined_prompt.json`
  - `explore_telemetry.json`

## Output

The best program from the run lives under
`~/.learning-harness/runs/oe/task_plan_synth/<ts>/best_program.md`.
`plan_synth` reads that file, extracts the `## Resolved prompt` line and
the fenced YAML hints block, and publishes them as `ctl.task.set`.
