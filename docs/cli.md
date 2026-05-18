# `harness` CLI

Everything dispatches through one entry point. `harness <cmd> --help` for per-subcommand details. This page is the index.

## Layout

```
~/.learning-harness/bin/harness          ← entry point
~/.learning-harness/cmd/<group>/<x>.sh   ← per-subcommand implementations
~/.learning-harness/shlib/common.sh      ← sourced logging/path helpers
```

## Lifecycle

| Command | What |
|---|---|
| `harness setup` | One-shot bootstrap: detect → install missing → link → wire shell. Idempotent. |
| `harness doctor` | Sanity check: claude + openclaw on PATH, env.sh sourced. Exits non-zero on problem. |
| `harness path` | Print HARNESS_ROOT. |
| `harness status` | Stack-component state table. Add `harness status detect` for installed-tool versions. |
| `harness shell` | Append `source ~/.learning-harness/env.sh` to `~/.zshrc` + `~/.bashrc`. Idempotent. |
| `harness install <tool>` | `claude | openclaw | all` |

## Stack control

| Command | What |
|---|---|
| `harness up [--no-ros] [--no-continuous] [--no-agents] [<comp>]` | Bring stack up in dependency order: redis → obs_bridge → **continuous** (the planner tier) → innate-os agents. `<comp>` to bring up only one. |
| `harness up continuous` | Just the continuous-planner tier (10 services — see below). |
| `harness up <service>` | One named service. Recognized names include all continuous services: `goal_router`, `task_supervisor`, `base_explore`, `vlm_depth_guide`, `task_filter_node`, `sampling_controller`, `perception_bridge`, `innate_logger`, `innate_uninavid`, `innate_training_node`. |
| `harness down [<comp>]` | Reverse order. |
| `harness restart <comp>` | Stop+start one component. |
| `harness status` | Per-component table including all continuous services. |
| `harness logs <comp> [--tail N]` | Tail per-component log from `state/logs/stack/`. |
| `harness redis {up\|down\|status\|ping\|shell\|logs\|url}` | Manage the Redis container. |
| `harness foxglove {up\|down\|status\|logs\|url}` | foxglove_bridge for live visualization. |
| `harness claude-shim {up\|down\|status\|ping\|logs\|url}` | OpenAI-compatible facade over Claude CLI; used by OpenEvolve and vlm_depth_guide. |

### Continuous-planner tier

`harness up continuous` brings up the long-running services that ARE the
robot's planner. The BT (`harness start`) signals these via small bus
messages — it never calls them as blocking skills.

| Service | What it does |
|---|---|
| `goal_router` | Redis `ctl.goal.override` + `ctl.task.set` → ROS `/arm_goal` + `/task/prompt` + `/arm_goal_override_active` pulse. |
| `task_supervisor` | Color-cycle state machine; emits `ctl.task.set`, `evt.task.progress`, `ctl.task.complete`. |
| `base_explore` | Slew-rate-limited `/cmd_vel` nudges toward the closest detection. |
| `vlm_depth_guide` | Detects EE-stall; asks claude-shim for Cartesian correction; emits `ctl.goal.override`. |
| `task_filter_node` | YOLO Detection3DArray → `/arm_goal`, gated by `/task/prompt` + override-active hold. |
| `sampling_controller` | MPPI rollouts toward `/arm_goal`. Search-mode defaults: 10s idle / 4s dwell (env-overridable: `HARNESS_ARM_SEARCH_*`). |
| `perception_bridge` | Cloud-perception ↔ ROS (`innate-os/ros2_ws/src/cloud/perception_bridge`). |
| `innate_logger` | Structured ROS event logger. |
| `innate_uninavid` | Nav safety layer (`/cmd_vel` → `/cmd_vel_scaled`). |
| `innate_training_node` | Training job management. |

## Behavior trees

| Command | What |
|---|---|
| `harness start [--tree PATH \| --smoke]` | Launch the BT to rule them all. Default: `learning-harness/root.json`. `--smoke` runs `smoke-root.json` (no bot needed). |
| `harness bt validate <tree.json>` | JSONSchema-check against `contracts/bt.schema.json`. |
| `harness bt run <tree.json> [--max-ticks N] [--tick-hz HZ] [--trace]` | Run a tree until SUCCESS / FAILURE / max-ticks. |
| `harness bt apply-patch <tree.json> <patch.json> [--out PATH]` | Apply RFC-6902 JSON Patch, re-validate, optionally write. |
| `harness bt respond [--once] [--model NAME]` | Stub responder for `llm_decision` leaves (publishes a deterministic reply on the LLM-leaf request channel). |

## Skills + agents (git repos)

| Command | What |
|---|---|
| `harness skills list` | Tabulate `~/skills/*` with success/failure exemplar counts. |
| `harness skills new <name>` | Scaffold `~/skills/<name>/{SKILL.md, skill.py, success/, failure/}`. |
| `harness skills {publish\|pull\|status\|peer-*}` | Git operations on the `${BOT_COLOR}-skills` repo. |
| `harness agents-share <sub>` | Same for `~/agents/`. |
| `harness agents <sub>` | Manage innate-os-side agents (harness_agent, role_agent, …). |
| `harness test-cycle [--only NAMES]` | Smoke every skill + agent: docstring markers, import, --help, serve_smoke. Final-pass regression. |

## Trial-related verbs

| Command | What |
|---|---|
| `harness reset` | Request bot reset + grounding snapshot to `state/snapshots/`. |
| `harness observe` | One-shot read of obs_bridge state. Read-only; doesn't reset. |
| `harness plan {online\|offline}` | Dispatch a planner (the online-planner skill or the high-planner agent). |
| `harness learn {start\|stop\|status\|replan}` | 3-tier orchestrator (legacy entry — `harness start` is the BT version). |
| `harness exp {plan\|run\|consolidate\|eval}` | Experiment lifecycle (legacy — see `info/LOOP.md`). |
| `harness episode close <trial-dir>` | Manual finalize + (deferred) HF push for a single trial. |
| `harness hf {trial\|skill\|experiment\|messages}` | Unified HuggingFace push surface. |

## Mounts + refs

| Command | What |
|---|---|
| `harness refs {list\|sync\|add\|path}` | VCS reference checkouts under `vendor/<name>/`. |
| `harness mounts {list\|link\|add\|path}` | Symlink mounts (currently just `innate-os`). |
| `harness link [--dry-run\|--force]` | Re-link shared `~/skills` and `~/agents` into tool homes. |

## OpenEvolve

| Command | What |
|---|---|
| `harness oe list` | Projects under `oe-skills/`. |
| `harness oe run <project> [args]` | Run a project end-to-end (auto-starts claude-shim unless `--no-shim`). |
| `harness oe stuck [--cycles N]` | "We're stuck on a bug" workflow — gather failure context, evolve a debug plan. See [`oe-stuck.md`](oe-stuck.md). |
| `harness oe path <project>` | Print project dir. |

## Env-var quick reference

The big-picture env vars `harness` itself respects:

| Var | Default | Notes |
|---|---|---|
| `HARNESS_ROOT` | `~/.learning-harness` | Set by `env.sh`. |
| `HARNESS_SKILLS_ROOT` | `~/skills` | Where skills are discovered. |
| `HARNESS_AGENTS_ROOT` | `~/agents` | Where agents are discovered. |
| `HARNESS_BOT_COLOR` | `marswhite` | Selects which `${BOT_COLOR}-skills/-agents` repo is canonical. |
| `HARNESS_REDIS_URL` | `redis://127.0.0.1:6379/0` | The bus. |
| `HARNESS_DRY_RUN=1` | — | Many subcommands preview without executing. |

Full per-skill / per-agent env reference: [`env-reference.md`](env-reference.md).
