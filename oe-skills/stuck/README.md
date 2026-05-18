# stuck — debug-plan evolver for `harness oe stuck`

When the robot has been failing the same task for a while, run:

```sh
harness oe stuck \
  --cycles 10 \
  --note "navigation skill keeps timing out on the doorway frame"
```

This:

1. Calls `lib/learn/oe_gather_context.py` which scans `~/.learning-harness/runs/`
   for the most recent failing trials, copies trial.json + tails of
   `log.jsonl`, `narration.jsonl`, `actions.jsonl`, `llm_traces.jsonl`
   into `context/trials/<id>/`, summarizes recent failures into
   `context/recent_failures.md`, pulls postmortem proposals (what's
   already been tried) into `context/already_tried.md`, and writes
   `context/manifest.json`.

2. Brings the Claude shim up (`harness claude-shim up`).

3. Runs OpenEvolve for N cycles (default 10) against
   `initial_program.md`. Each cycle, Claude:
     - Reads the context bundle (Read tool)
     - Optionally WebSearches the exact error string and WebFetches
       relevant GitHub issues / ROS Answers threads
     - Rewrites the document to replace `_TBD_` with specifics
     - Avoids re-suggesting anything from `already_tried.md`

4. Writes the best document to
   `~/.learning-harness/runs/oe/stuck/<timestamp>/best/best_program.md`.

## Rubric (`evaluator.py`)

| dimension     | reward                                                              |
| ------------- | ------------------------------------------------------------------- |
| sections      | required headings present (Root-cause, Why prior attempts, …)       |
| anchors       | real on-disk path refs (`~/.learning-harness/`, `~/skills/`, …)     |
| concrete_cli  | concrete CLI commands (`harness …`, `ros2 …`, `redis-cli`, …)       |
| cloud_logs    | mentions ros2 bag + episode.h5 + HuggingFace push                   |
| web_debug     | mentions WebSearch / WebFetch / cites URLs                          |
| tbd_filled    | `_TBD_` placeholders removed                                        |
| novelty       | does NOT repeat already_tried.md proposals                          |

`combined_score` = mean of the seven dimensions.

## When to invoke

Manually for now: `harness oe stuck`.

Auto-trigger TODO: a future patch to `~/skills/low-executor/skill.py`
should bump a per-skill failure counter from `evt.attempt.failure` and
spawn `harness oe stuck --cycles 10` when it reaches 5 consecutive
failures on the same `spec.skill`. The output dir will then be
referenced from `runs/exp-<id>/orchestrator.jsonl` as a sidecar.
