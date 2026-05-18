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
harness up              # redis (required) + obs_bridge (if ros2 sourced) + agents
harness status          # state table — every component should be `up`
```

If you don't have ROS sourced, `obs_bridge` skips cleanly with a warning. Without it you can still run pure-engine trees (no rosbag, no real act.cmd).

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

This brings up the parallel composite `ingest-daemon ‖ trial-loop ‖ janitor`. Concretely:

- **ingest-daemon** — `low-ingest` subscribes to every bus channel and dispatches per `contracts/routes.yaml`.
- **trial-loop** — wraps the trial lifecycle (reset → publish ctl.trial.start → run skill chain → publish ctl.trial.stop) in a retry. Real per-trial work goes inside this subtree.
- **janitor** — hourly: `push_and_prune` walks `runs/` for trial dirs older than 1h, batches HF upload, verifies via repo file listing, then prunes heavy files (bag, h5 on failure, jsonl bodies > 1MB).

`success_on_one` on the parallel means: the tree completes when *any* of the three finishes. By design ingest-daemon and janitor run forever; trial-loop is `retry(n=3)` over trial iterations, so it's the natural terminator.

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
