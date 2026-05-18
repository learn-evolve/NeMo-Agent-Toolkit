# learning-harness docs

User-facing manual. For internal design notes see `info/`.

## Read in this order

| If you want to… | Start here |
|---|---|
| Get a working trial running on the bot | [`getting-started.md`](getting-started.md) |
| Understand how the pieces fit | [`architecture.md`](architecture.md) |
| Look up a `harness …` subcommand | [`cli.md`](cli.md) |
| Author or edit a behavior tree (JSON) | [`bt-authoring.md`](bt-authoring.md) |
| Understand the root orchestration tree | [`orchestration.md`](orchestration.md) |
| Configure rosbag recording / HuggingFace push / disk cleanup | [`hf-and-disk.md`](hf-and-disk.md) |
| Harvest training data (YOLO + grasp + Groot) from trials | [`data-pipeline.md`](data-pipeline.md) |
| Read an `index.json` trial manifest | [`trial-index.md`](trial-index.md) |
| Look up a skill (`bt-runner`, `bag-recorder`, …) | [`skills.md`](skills.md) |
| Look up an LLM agent (`high-planner`, `mid-corrector`, …) | [`agents.md`](agents.md) |
| Set an env var | [`env-reference.md`](env-reference.md) |
| Debug a failure | [`troubleshooting.md`](troubleshooting.md) |

## Other pages already in this directory

- [`oe.md`](oe.md), [`oe-stuck.md`](oe-stuck.md) — running OpenEvolve programs from the harness
- [`claude-shim.md`](claude-shim.md) — OpenAI-compatible facade over Claude CLI; used by OpenEvolve
- [`info/INTERFACING.md`](info/INTERFACING.md), [`info/LOOP.md`](info/LOOP.md), [`info/RECOMMENDATIONS.md`](info/RECOMMENDATIONS.md) — design notes & historical context

## What this system is, in one paragraph

A self-evolving robot learning loop built on three concurrent tiers.

**Tier 1 — Continuous planner**: a set of long-running ROS2 + Python
services (`task_filter_node`, `sampling_controller`, `base_explore`,
`vlm_depth_guide`, `goal_router`, `task_supervisor`, plus the
`innate-os/ros2_ws/src/cloud/*` nodes) that *are* the planner. They
react forever to small bus messages and ROS topics.

**Tier 2 — BT planner** (`bt-runner`, py_trees): emits `ctl.task.set` /
`ctl.goal.override` / `ctl.trial.*` and observes the continuous planner
via `bus_wait` on `ctl.task.complete` / `evt.task.progress` /
`evt.stuck.detected`. **It never calls blocking pick/arm skills.**

**Tier 3 — Skill-author cloud loop**: every `evt.attempt.failure` streak
fires `high-skill-author` (Claude Opus, via the local claude-shim) which
writes a new `~/skills/<name>/skill.py` or patches a subtree. Per-trial
`high-postmortem` writes `summary.md` + `proposal.md` + `proposal.diff`,
and `mid-corrector` (Haiku, ~2 Hz) proposes live `ctl.plan.amend` from
the rolling obs/evt buffer.

The `janitor` runs hourly and pushes finalized trial dirs (rosbag + HDF5
+ JSONL sidecars + `index.json`) to HuggingFace, pruning local disk only
after read-back confirms the push.

## Conventions used in these docs

- Paths are absolute from `~/.learning-harness/` unless prefixed with `~/skills` or `~/agents` (which live outside the harness, in separate per-bot-color git repos).
- Commands assume `source ~/.learning-harness/env.sh` has been run so `harness` is on `$PATH`.
- "Trial dir" means `runs/exp-<exp_id>/trials/<trial_id>/` — the canonical artifact layout owned by `log-stream` plus `bag/` (from `bag-recorder`) and `index.json` / marker files (from `trial_index` / janitor).
