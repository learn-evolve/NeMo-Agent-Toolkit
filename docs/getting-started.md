# Getting started

A minimum path from "fresh shell" to "watching a trial run."

## 1. One-time install

```sh
~/.learning-harness/setup.sh        # detect → install missing CLIs → link → wire shell
source ~/.zshrc                     # or open a new shell — adds `harness` to PATH
harness doctor                      # confirms claude + openclaw on PATH, env wired
```

`setup.sh` is idempotent; re-run anytime.

## 2. Secrets

Drop one-line files in `state/secrets/`:

```sh
echo 'sk-ant-…' > ~/.learning-harness/state/secrets/anthropic.txt
echo 'hf_…'     > ~/.learning-harness/state/secrets/hf.txt
```

The mid-corrector + high-tier agents read `state/secrets/anthropic.txt` via `HARNESS_ANTHROPIC_API_KEY_FILE`; the janitor reads `HF_TOKEN` (export it from the secret file in your shell rc, or set `HARNESS_HF_TOKEN_FILE`).

```sh
export HF_TOKEN="$(cat ~/.learning-harness/state/secrets/hf.txt)"
export ANTHROPIC_API_KEY="$(cat ~/.learning-harness/state/secrets/anthropic.txt)"
```

## 3. Bring up the stack

```sh
harness up              # redis → obs_bridge → continuous-planner services → agents
harness status          # state table — every component should be `up`
```

`harness up` brings four groups up in dependency order:

| Group                  | Purpose                                                                  | Skip flag             |
|------------------------|--------------------------------------------------------------------------|-----------------------|
| `redis`                | The bus (required).                                                      | — (always required)   |
| `obs_bridge`           | ROS2 ↔ Redis pipe. Needs `ros2` on PATH.                                 | `--no-ros`            |
| `continuous`           | Tier-1 planner services (see below).                                     | `--no-continuous`     |
| `agents`               | innate-os agents (harness_agent, role_agent).                            | `--no-agents`         |

The **`continuous` group** is the real planner — long-running peer services
that react to bus + ROS messages:

| Service                | What it does                                                              |
|------------------------|---------------------------------------------------------------------------|
| `goal_router`          | redis `ctl.goal.override` + `ctl.task.set` → ROS `/arm_goal` + `/task/prompt` + `/arm_goal_override_active` |
| `task_supervisor`      | color-cycle state machine; emits `ctl.task.set`, `evt.task.progress`, `ctl.task.complete` |
| `base_explore`         | nudges `/cmd_vel` toward detections (slew-rate-limited, smooth)           |
| `vlm_depth_guide`      | detects EE-stall + asks claude-shim for Cartesian correction              |
| `task_filter_node`     | YOLO Detection3DArray → `/arm_goal` gated by `/task/prompt`               |
| `sampling_controller`  | MPPI rollouts toward `/arm_goal`; SEARCH mode when idle (chill defaults: 10s idle, 4s dwell) |
| `perception_bridge`    | cloud-perception ↔ ROS bridge (`innate-os/ros2_ws/src/cloud/perception_bridge`) |
| `innate_logger`        | structured ROS event logger                                               |
| `innate_uninavid`      | navigation safety layer (`/cmd_vel` → `/cmd_vel_scaled`)                  |
| `innate_training_node` | training job management                                                   |

Granular control:

```sh
harness up continuous                # just bring up the planner tier
harness up goal_router               # one service by name
harness down sampling_controller     # stop one service
harness status                       # per-component table
```

Sampling-controller search behavior is env-overridable:

```sh
HARNESS_ARM_SEARCH_ENABLED=true HARNESS_ARM_SEARCH_IDLE_SEC=10.0 \
  HARNESS_ARM_SEARCH_DWELL_SEC=4.0 harness up sampling_controller
```

If you don't have ROS sourced, `obs_bridge`, `sampling_controller`,
`task_filter_node`, and the four `innate_*` cloud nodes skip cleanly
with a warning. Without ROS you can still run pure-engine trees.

## 4. First — a pure-engine smoke

No bot, no ROS, no API keys needed. Proves bt-runner, the compiler, and the bus work.

```sh
harness start --smoke
```

That runs `learning-harness/smoke-root.json` to SUCCESS. You should see `[bt-runner …]` narration on stderr and an `evt.log smoke.done` on Redis.

## 5. Run the real orchestrator tree

```sh
harness start                       # runs learning-harness/root.json (the default)
```

This brings up the parallel composite `ingest-daemon ‖ trial-loop ‖ janitor ‖ harvest`. Concretely:

- **ingest-daemon** — `low-ingest` subscribes to every bus channel and dispatches per `contracts/routes.yaml`.
- **trial-loop** (`subtrees/trial-loop.json`, `v3-event-driven`) — wraps a
  retry-loop around one trial iteration. Each iter emits `ctl.task.set` /
  `ctl.trial.start` / `ctl.trial.go`, then `bus_wait`s on
  `ctl.task.complete` (with a fallback `always_success` so wall-clock
  timeouts close the trial), then emits `ctl.trial.stop`. **No blocking
  pick/arm skill leaves** — the continuous services do all the work; the
  BT just signals + observes.
- **janitor** — hourly: `push_and_prune` walks `runs/` for trial dirs older than 1h, batches HF upload, verifies via repo file listing, then prunes heavy files (bag, h5 on failure, jsonl bodies > 1MB).
- **harvest** — pulls YOLO crops + grasp samples from finalized trials for fine-tuning.

`success_on_one` on the parallel means: the tree completes when *any* of the children finishes. By design ingest-daemon, janitor, and harvest run forever; trial-loop is `retry(n=3)` over trial iterations, so it's the natural terminator.

## 6. Watch a trial

In another shell:

```sh
# Bus tail
redis-cli psubscribe 'evt.log' 'obs.proprio' 'act.cmd' 'ctl.*'

# Watch the trial dir take shape
watch -n 1 'ls -la ~/.learning-harness/runs/exp-*/trials/*/'

# When a trial closes, read the LLM-parseable summary
cat ~/.learning-harness/runs/exp-*/trials/*/index.json | jq '{trial_id, skill, outcome, bag, hdf5, hf}'
```

## 7. Push something to HuggingFace manually

The hourly janitor will eventually push everything. If you want it now:

```sh
# One specific trial dir, immediate per-trial push
HARNESS_HF_PUSH_PER_TRIAL=1 \
  python3 ~/skills/episode-close/skill.py close \
  ~/.learning-harness/runs/exp-default/trials/<trial-id>
```

Or trigger the janitor to drain everything older than zero seconds (test mode):

```sh
python3 -c "
from harness.bt_compile import compile_tree, TickCtx
from pathlib import Path
import os
tree = {'version':1,'tree_id':'manual-drain',
  'root':{'type':'push_and_prune','name':'now','min_age_s':0,
   'max_per_tick':32,'require_confirm':True,'dry_run':False}}
root = compile_tree(tree, TickCtx(harness_root=Path.home()/'.learning-harness'),
                    base_dir=Path('/tmp'))
for _ in range(3):
    root.tick_once()
print(root.status)
"
```

## 8. Common verbs

```sh
harness start [--smoke]                # launch the BT
harness bt validate <tree.json>        # JSONSchema-check a tree
harness bt run <tree.json> [--trace]   # run one tree
harness test-cycle                     # smoke every skill + agent
harness skills list                    # what's discoverable under ~/skills
harness redis up | down | status       # the bus container
harness logs <component>               # stack-component log tail
harness doctor                         # sanity check
```

See [`cli.md`](cli.md) for the full surface.

## Where to look when something breaks

- `state/logs/stack/` — per-component logs (redis, obs_bridge, agents)
- `runs/exp-<id>/trials/<id>/log.jsonl` — per-trial event stream
- `runs/exp-<id>/trials/<id>/narration.jsonl` — LLM CoT + metrics
- `runs/exp-<id>/trials/<id>/index.json` — LLM-parseable summary; always read this first
- [`troubleshooting.md`](troubleshooting.md) — common failure modes
