# Troubleshooting

What to check when something doesn't behave. Organized by symptom.

## `harness ...` not on PATH

```sh
source ~/.learning-harness/env.sh
# OR — make it permanent:
harness shell                              # writes one `source` line to ~/.zshrc + ~/.bashrc
```

## `harness test-cycle` shows failures

The first run after a fresh checkout will show two failures:
- `skill/pick_block`: missing Success/Failure/Metrics docstring markers
- `skill/stuck_recovery`: AttributeError on import

Both were pre-existing at the time docs were written. Other failures usually mean:

- **`narration_imported: Narration not imported`** — `pylib/` not on PYTHONPATH. Source env.sh.
- **`import: ModuleNotFoundError: anthropic`** — uv env missing or stale. `cd ~/.learning-harness && uv sync` (or `pip install anthropic` into the active env).
- **`serve_smoke: no narration heard (verb=serve)`** — agent startup is too slow for the 1s smoke window. Usually a heavy import at module load. Defer the import (see `mid-corrector`'s `_ensure_client()` pattern).
- **`docstring: missing markers`** — open the skill's `skill.py` docstring; add `Success:`, `Failure:`, `Metrics:` blocks.

## `harness start` fails immediately

```sh
harness bt validate ~/.learning-harness/learning-harness/root.json
# If FAIL: read the error and fix the JSON.
```

If validate passes but `harness start` crashes:

```sh
# Run it standalone with verbose tracing
python3 ~/skills/bt-runner/skill.py run-tree \
  ~/.learning-harness/learning-harness/root.json --trace --max-ticks 50
```

The trace prints `[tick N] root → STATUS` per tick; the failing leaf appears in the narration above.

## No `act.cmd` reaches the robot

Two layers:

1. **Are bus messages being published?**
   ```sh
   redis-cli psubscribe 'act.cmd' &
   harness bt run learning-harness/smoke-root.json   # or trigger a real trial
   ```
   If you see `act.cmd` payloads → low-tier is healthy.

2. **Is `low-executor` forwarding to ROS?**
   Currently the ROS bridge half of `low-executor` is **stubbed** — it validates `ctl.plan.amend` but doesn't republish `act.cmd` to ROS topics. The bot won't move from BT publishes alone; trials still need the obs_bridge ROS-side action client (`maurice_arm_planner` etc.) wired through `innate-os/ros2_ws/src/cloud/`. See `info/INTERFACING.md §7.1`.

## `mid-corrector` not firing

```sh
# Confirm the agent is running
ps aux | grep mid-corrector

# Tail its bus output
redis-cli psubscribe 'ctl.plan.amend' 'evt.annotate' 'evt.log' &

# Confirm Anthropic key resolves
python3 -c "
import os
key = os.environ.get('ANTHROPIC_API_KEY')
print('env  ANTHROPIC_API_KEY set:', bool(key))
fp = os.environ.get('HARNESS_ANTHROPIC_API_KEY_FILE')
print('file path:', fp)
if fp:
    from pathlib import Path
    p = Path(fp).expanduser()
    print('  exists:', p.exists(), 'len:', len(p.read_text().strip()) if p.is_file() else 0)
"
```

If the agent narrates `anthropic_unauth`, the key didn't resolve. Mid-corrector only narrates this once per session.

## `harness start` runs but no trial dir appears

`log-stream` opens the trial dir on `ctl.trial.start`. If you don't see `runs/exp-*/trials/`:

```sh
# Was the message even published?
redis-cli psubscribe 'ctl.trial.start' &

# Is log-stream in the routes?
grep -A3 '"ctl.trial.start"' ~/.learning-harness/contracts/routes.yaml

# Is low-ingest running?
harness status | grep low-ingest
```

The default `root.json` runs `low-ingest serve` as the first child of the parallel. If it's not the `ingest-daemon` leaf in your tree, add it.

## `bag-recorder` not recording

```sh
which ros2                                 # must exist
echo $ROS_DISTRO                           # confirms ROS is sourced
```

If `ros2` isn't on PATH, bag-recorder narrates `bag.skipped reason=no_ros2` and returns 0. Source your ROS humble setup + the innate-os overlay:

```sh
source /opt/ros/humble/setup.bash
source ~/innate-os/ros2_ws/install/setup.bash
```

If ros2 IS on PATH but no bag/ dir appears in the trial: check `bag.pid` and the bag log:

```sh
TRIAL_DIR=~/.learning-harness/runs/exp-.../trials/...
cat "$TRIAL_DIR/bag.pid"                    # PID of the recorder
ps -p $(cat "$TRIAL_DIR/bag.pid")           # is it alive?
cat "$TRIAL_DIR/bag.log"                    # rosbag2's stderr — look for "topic not found"
```

Topic-not-found is the usual culprit. Override `HARNESS_BAG_TOPICS` to a list you've confirmed exists with `ros2 topic list`.

## HF push not happening

Most common: no `HF_TOKEN`.

```sh
echo $HF_TOKEN | head -c 8                  # should print "hf_…"
```

If set, check what episode-close is narrating:

```sh
redis-cli psubscribe 'evt.log' | grep episode
```

Expect `episode.push.deferred owner=janitor` after every trial in default mode. To trigger an immediate push: `HARNESS_HF_PUSH_PER_TRIAL=1`.

For the janitor: check it's actually ticking. Tail `evt.log` for `janitor.cycle.start` / `janitor.cycle.done`. Hourly cadence by default — to force a drain now, see the snippet in [`hf-and-disk.md`](hf-and-disk.md#running-the-janitor-manually).

## Disk filling up

Janitor's prune phase only runs after `.hf_verified`. If HF is unreachable, trials accumulate `.hf_pushed`-but-not-verified and pruning halts.

```sh
# Count trial dirs without .hf_verified
find ~/.learning-harness/runs -name "trial.json" -printf "%h\n" | \
  while read d; do
    [ -f "$d/.hf_verified" ] || echo "$d"
  done | wc -l
```

Mitigations:
- Confirm HF is reachable: `huggingface-cli whoami`
- Force a drain (see [`hf-and-disk.md`](hf-and-disk.md#running-the-janitor-manually))
- As a last resort: `harness bt run` a one-shot `push_and_prune` with `dry_run=true` to inventory candidates without HF

## Schema validation fails on a tree

`harness bt validate <tree.json>` prints the error path. Common causes:

- **`'children'` empty**: composites need `minItems: 1`. Add a leaf.
- **Unknown `type`**: `contracts/bt.schema.json#Node.oneOf` is the canonical list. Use the names from [`bt-authoring.md`](bt-authoring.md).
- **`additionalProperties`**: every leaf/composite has a closed shape — extra fields fail. Re-read the schema for that node.
- **Subtree cycle**: a subtree referenced by another subtree referencing the first — caught at compile time, error path includes both file paths.

## `evt.attempt.failure` 5-streak doesn't fire skill-author

It does — but skill-author is **Phase A stub**. The agent receives the invocation, narrates `skill.authored.skipped`, doesn't actually write a skill. This is by design. Phase B (real authoring with Claude) is the natural next milestone.

```sh
# Confirm the agent IS getting invoked
redis-cli psubscribe 'evt.log' | grep skill.authored
```

If you see `skill.authored.skipped` events, the routing works. If not, check the streak counter (the route's `on-streak: {count: 5}` resets on any non-matching message between failures).

## A specific skill leaf in a tree fails immediately

```sh
# Run the skill directly with the same args
python3 ~/skills/<name>/skill.py <args>     # what does it print?
```

Common: `timeout_s` too small. The default is 30s — Opus or OpenEvolve leaves *will* hit it. Set `timeout_s: 1800` explicitly in the leaf JSON.

## Where to file context when escalating

A failure report wants:
- **The exact command** that triggered the issue (with env vars set)
- **`harness status` output** at the time of failure
- **The trial dir** (if a trial was running): `runs/exp-<id>/trials/<id>/`
- **`evt.log` and `narration.jsonl`** tails — paste the last 50 lines of each
- **`harness test-cycle`** output to confirm baseline health

That bundle reproduces almost every issue without back-and-forth.
