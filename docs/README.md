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

A three-tier robot learning loop. **HIGH** (Claude Opus, on-demand) plans trials, writes postmortems, authors skills. **MID** (Claude Haiku, ~2 Hz) nudges parameters live during a trial via tool-use `PlanAmend` messages. **LOW** is deterministic Python — skills under `~/skills/` that publish `act.cmd` and read `obs.*` from a Redis bus. A **py_trees behavior tree** (JSON-authored, patchable by the LLMs) orchestrates everything: trial lifecycle, mid-corrector, postmortem, and an hourly **janitor** that pushes every trial dir (rosbag + HDF5 + JSONL sidecars + `index.json`) to HuggingFace and prunes local disk only after read-back confirms the push.

## Conventions used in these docs

- Paths are absolute from `~/.learning-harness/` unless prefixed with `~/skills` or `~/agents` (which live outside the harness, in separate per-bot-color git repos).
- Commands assume `source ~/.learning-harness/env.sh` has been run so `harness` is on `$PATH`.
- "Trial dir" means `runs/exp-<exp_id>/trials/<trial_id>/` — the canonical artifact layout owned by `log-stream` plus `bag/` (from `bag-recorder`) and `index.json` / marker files (from `trial_index` / janitor).
