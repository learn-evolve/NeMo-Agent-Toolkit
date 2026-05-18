# HuggingFace push + disk management

How rosbags, HDF5, logs, and the `index.json` tombstone flow from local disk to HF and back.

## The policy in one paragraph

Every trial writes **everything** locally first: rosbag, episode.h5, JSONL sidecars, postmortem markdown, `index.json`. Every hour the **janitor** BT leaf walks `runs/` for trial dirs older than 1 h, uploads the *full* dir to HF as a dataset commit, **verifies** the upload by re-listing repo files, *then* prunes heavy files locally (bag always, h5 on failure only, jsonl bodies > 1 MB). The tombstone (`index.json` + `trial.json` + marker files) always survives so LLMs can audit without HF round-trips. **HF gets everything, success and failure — disk pruning is local-cache hygiene, never data loss.**

## The three actors

| Actor | Where it lives | What it does |
|---|---|---|
| `bag-recorder` skill | `~/skills/bag-recorder/` | Runs `ros2 bag record` per trial; writes `bag.READY` marker on clean close |
| `episode-close` skill | `~/skills/episode-close/` | On `ctl.trial.stop`: waits for postmortem + bag, writes `index.json`, by default narrates `episode.push.deferred owner=janitor` |
| `push_and_prune` leaf | compiled from `bt_compile.py`, used in `learning-harness/subtrees/janitor.json` | Each hourly tick: push every aged trial dir, verify, then prune |

## bag-recorder

Bus-routed via `contracts/routes.yaml`:

```yaml
"ctl.trial.start":
  - log-stream
  - bag-recorder              # spawns: ros2 bag record -o runs/<exp>/trials/<id>/bag/ <topics>

"ctl.trial.stop":
  - log-stream
  - bag-recorder              # SIGINT → wait for metadata.yaml → write bag.READY
  - high-postmortem
  - episode-close
```

Default topic list (override via `HARNESS_BAG_TOPICS`, comma-separated, or `__ALL__`):

```
/joint_states  /odom  /tf  /tf_static
/perception/target_pose  /perception/cloud_action  /arm/status
/mars/main_camera/left/image_raw  /mars/main_camera/right/image_raw  /mars/arm/image_raw
```

Compression: zstd file-mode (whole bag compressed once at close). `HARNESS_BAG_COMPRESS=off` to disable.

Graceful skip: if `ros2` isn't on PATH, narrates `bag.skipped reason=no_ros2` and returns 0. No harm done.

**Bag layout after a clean trial:**

```
runs/exp-<id>/trials/<id>/
├── bag/
│   ├── metadata.yaml          ← rosbag2 close marker (this is what bag-recorder waits for)
│   ├── <bag>.db3.zstd         ← the compressed bag
│   └── …
└── bag.READY                  ← {"ts": ..., "bag_size_b": N, "topic_count": K, "duration_s": s}
```

## episode-close

Two modes:

| Mode | Trigger | Behavior |
|---|---|---|
| **Deferred** (default) | `HARNESS_HF_PUSH_PER_TRIAL` unset / 0 | Wait up to `HARNESS_EPISODE_WAIT_S` (default 5s) for postmortem + bag.READY → write `index.json` → narrate `episode.push.deferred owner=janitor` → exit 0 |
| **Per-trial** | `HARNESS_HF_PUSH_PER_TRIAL=1` | Same finalize, plus immediate `upload_folder()`. On success writes `.hf_pushed` marker so the janitor's push phase short-circuits to verify+prune for this trial |

Per-trial mode is the escape hatch for users who want every trial on HF immediately. Janitor handles either case correctly.

## push_and_prune (the janitor leaf)

The `push_and_prune` JSON node compiles into a py_trees behavior with this lifecycle per tick:

```
scan runs/ for trial dirs:
  has trial.json with closed_ts older than min_age_s
  AND not (.hf_verified AND .pruned)
  → candidates

for each candidate (up to max_per_tick):
  if no .hf_pushed:
      upload_folder()                  # full trial dir → HF dataset repo
      write .hf_pushed {commit_url, repo_id, path_in_repo}
      refresh index.json
      return RUNNING / next tick continues

  elif no .hf_verified:
      HfApi().list_repo_files()        # confirm trial.json appears in repo
      write .hf_verified
      refresh index.json

  elif require_confirm and not .pruned:
      delete bag/                                          # always (it's on HF)
      delete episode.h5 if outcome != success              # successes keep h5
      truncate *.jsonl > 1 MB with tombstone line          # body is on HF
      write .pruned {freed_b, removed[]}
```

Every phase is **idempotent** — partial completion across a crash or SIGTERM is fine; next run resumes from the next missing marker.

### Tree parameters

| Field | Default | Notes |
|---|---|---|
| `min_age_s` | `3600` | Only trials closed ≥ this old are eligible. Janitor subtree's outer `wait_seconds: 3600` plus this gives "trials closed at least an hour ago." |
| `max_per_tick` | `8` | Cap on trials processed per tick to bound latency. |
| `require_confirm` | `true` | Must `.hf_verified` before pruning. **Always true in production.** |
| `dry_run` | `false` | Skip HF + delete; just narrate and refresh index. |
| `delete_h5_on_failure` | `true` | Delete `episode.h5` for failure trials after verify (keeps disk lean). Successes always keep h5 locally for fast ML training access. |

## Marker files written into each trial dir

| File | Written by | Meaning |
|---|---|---|
| `trial.json` | `log-stream` | Spec + outcome + opened/closed timestamps |
| `bag.pid` | `bag-recorder.start` | PID of the live `ros2 bag record` process |
| `bag.READY` | `bag-recorder.stop` | Bag closed cleanly; carries `{bag_size_b, topic_count, duration_s}` |
| `index.json` | `episode-close` + janitor (refreshed) | LLM-parseable trial manifest; see [`trial-index.md`](trial-index.md) |
| `.hf_pushed` | `push_and_prune` phase 1 (or `episode-close` per-trial mode) | Carries `{commit_url, repo_id, path_in_repo, ts}` |
| `.hf_verified` | `push_and_prune` phase 2 | Confirms read-back found the trial in repo |
| `.pruned` | `push_and_prune` phase 3 | Carries `{freed_b, removed[]}` |
| `episode.h5` | `log-stream` (lazy on first obs.*) | Compact ML artifact; kept on success, pruned on failure |
| `bag/` | `bag-recorder` | Rosbag directory; pruned after `.hf_verified` |

After a complete cycle, the trial dir looks like:

```
runs/exp-<id>/trials/<id>/
├── trial.json                  ← spec + outcome (always present)
├── index.json                  ← LLM-parseable summary (always present)
├── .hf_pushed                  ← commit URL
├── .hf_verified                ← confirmed
├── .pruned                     ← {removed: ["bag/", "episode.h5", "log.jsonl"], freed_b: ...}
├── episode.h5                  ← kept only on success
├── log.jsonl                   ← may be truncated to tombstone
├── narration.jsonl             ← small; kept
└── (bag/ deleted)
```

Net local footprint per trial drops from ~hundreds-of-MB to a few KB. Full bundle remains on HF in `<bot-color>/skill-<name>-episodes/exp-<id>/<trial-id>/`.

## Repo naming

```
${HARNESS_HF_NAMESPACE:-marswhite-bot}/skill-<skill-name>-episodes
                                       └─ taken from trial.json.spec.skill
```

One dataset repo per skill. Each commit covers one trial. Trial bundles live at `exp-<id>/<trial-id>/` inside the repo.

To override the namespace: `export HARNESS_HF_NAMESPACE=mylab`. To override the whole repo id (e.g. one shared repo for everything): `export HF_REPO_OVERRIDE=mylab/all-trials`.

## Running the janitor manually

The hourly cycle is just a subtree under `root.json`. If you want to drain backlog right now:

```sh
python3 -c "
from harness.bt_compile import compile_tree, TickCtx
from pathlib import Path
tree = {'version':1,'tree_id':'manual-drain',
  'root':{'type':'push_and_prune','name':'drain',
    'min_age_s': 0,            # process everything
    'max_per_tick': 32,
    'require_confirm': True,
    'dry_run': False,           # set True to preview without HF/delete
    'delete_h5_on_failure': True}}
root = compile_tree(tree, TickCtx(harness_root=Path.home()/'.learning-harness'),
                    base_dir=Path('/tmp'))
for _ in range(5):
    root.tick_once()
print(root.status)
"
```

## Reading back from HF

```python
from huggingface_hub import HfApi, hf_hub_download
api = HfApi()
files = api.list_repo_files(repo_id="marswhite-bot/skill-pick_block-episodes",
                            repo_type="dataset")
# Filter to one trial
trial_files = [f for f in files if f.startswith("exp-foo/trial-001/")]
# Download the bag
local = hf_hub_download(repo_id="marswhite-bot/skill-pick_block-episodes",
                        filename="exp-foo/trial-001/bag/<...>.db3.zstd",
                        repo_type="dataset")
```

## Disk-pressure safety

The janitor never deletes a bag (or any heavy file) unless `.hf_verified` exists. So if HF is unreachable, the janitor harmlessly accumulates `.hf_pushed`-but-not-verified state and stops pruning. Disk fills slowly under those conditions, but no data is lost.

To monitor: tail `evt.log` for `janitor.cycle.done` events and inspect `state/logs/stack/` for narration warnings. If disk pressure becomes a problem before the bot trusts the cycle, set `min_age_s` lower in `subtrees/janitor.json` to drain faster, or run the manual drain snippet above.

## What does NOT push to HF

- Anything under `state/secrets/` (gitignored, not in trial dirs).
- The `pylib/` shared lib (it's harness infra, not trial data).
- OpenEvolve run dirs (`runs/oe/`, `runs/openevolve/`) — those have a different push path (`harness oe`); see [`oe.md`](oe.md).
- Anything outside `runs/exp-*/trials/`.
