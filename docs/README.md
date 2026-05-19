# learning-harness docs

Six documents. Read in order if you're new; jump in if you know what you want.

| # | File | What's inside |
|---|------|---------------|
| 1 | this file (`README.md`) | Index + one-paragraph system summary |
| 2 | [`getting-started.md`](getting-started.md) | Install, env vars, CLI cheatsheet, first BT run |
| 3 | [`architecture.md`](architecture.md) | 3-tier system, agents + skills inventory, orchestration tree, conventions, mermaid flowcharts |
| 4 | [`bt-authoring.md`](bt-authoring.md) | BT JSON schema, authoring patterns, OpenEvolve refinement, stuck-recovery, postmortem→refine loop |
| 5 | [`data-pipeline.md`](data-pipeline.md) | Trial dirs, `index.json`, bag recording, HuggingFace push, harvest + label pipeline |
| 6 | [`troubleshooting.md`](troubleshooting.md) | Common failure modes by symptom, claude-shim notes, recovery procedures |

Design notes that didn't fit into the manual live in [`info/`](info/) — INTERFACING, LOOP, RECOMMENDATIONS.

## What this system is, in one paragraph

A self-evolving robot learning loop on three concurrent tiers.

- **LOW** — long-running ROS2 + Python services on a Redis bus
  (`sampling_controller`, `task_supervisor`, `goal_router`, `base_explore`,
  `vlm_depth_guide`, `inspect_scene`, `look_around_inspector`,
  `bt-runner`, `log-stream`, …). These ARE the planner. They react
  forever to small bus messages.
- **MID** — event-driven critics (`mid-corrector` ~2 Hz Haiku,
  `look_around_inspector`/`inspect_scene` slow VLM tick) that nudge the
  active plan via small Redis messages.
- **HIGH** — cloud agents fired on threshold events (`high-postmortem`
  on every `ctl.trial.stop`, `high-skill-author` on 5-failure streak,
  `high-planner` on replan). Outputs are artifacts (proposals, new
  skills) — not real-time decisions.

The BT (`bt-runner`) is the conductor: it SIGNALS the continuous planner
via `bus_emit` and OBSERVES via `bus_wait`. It never calls a blocking
pick/arm skill leaf. The `janitor` pushes finalized trial dirs (rosbag +
HDF5 + JSONL sidecars + `index.json`) to HuggingFace hourly and prunes
local disk only after read-back confirms the push.

## Conventions

- Paths are absolute from `~/.learning-harness/` unless prefixed with `~/skills` or `~/agents` (separate per-bot-color git repos).
- Commands assume `source ~/.learning-harness/env.sh` is on PATH.
- "Trial dir" = `runs/exp-<exp_id>/trials/<trial_id>/`, owned by `log-stream`.
