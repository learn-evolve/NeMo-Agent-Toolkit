# Data pipeline — trial dirs, HuggingFace, harvest

How a trial run becomes a YOLO fine-tune set, a grasp-pose dataset, and
(eventually) a LeRobot dataset for Groot fine-tuning. Local disk
hygiene runs on top.

## Trial dir lifecycle

```
                       ┌────────────────────────┐
                       │  trial runs            │
                       │  obs_bridge → bus      │
                       │  log-stream writes     │
                       │    log.jsonl,          │
                       │    episode.h5,         │
                       │    actions.jsonl       │
                       │  bag-recorder writes   │
                       │    bag/ (rosbag2)      │
                       └───────────┬────────────┘
                                   │ ctl.trial.stop
                                   ▼
                       ┌────────────────────────┐
                       │  episode-close         │  writes index.json,
                       │                        │  narrates push.deferred
                       └───────────┬────────────┘
                                   │
                                   │ ~1 hour later
                                   ▼
                       ┌────────────────────────┐
                       │ janitor.push_and_prune │  uploads → .hf_pushed
                       │                        │  list_repo_files
                       │                        │  → .hf_verified
                       │                        │  prune heavy files
                       └───────────┬────────────┘
                                   ▼
                  ┌─ harvest (~15 min) ──────┐
                  │  data-harvester           │  rosbag → YOLO crops + grasps
                  │  vlm-labeler (Haiku 4.5)  │  crops → labeled YOLO format
                  └────────────┬──────────────┘
                               ▼
                  ┌─ (manual / scheduled) ────┐
                  │  push aggregated datasets │  ${NS}/yolo-<color>
                  │                            │  ${NS}/grasp-<color>
                  │                            │  ${NS}/lerobot-<color>
                  └────────────┬───────────────┘
                               ▼
                  ┌─ training ─────────────┐
                  │  YOLO fine-tune        │  ultralytics yolo train
                  │  Grasp model train     │  custom
                  │  Groot N1 fine-tune    │  LeRobot dataset → groot/finetune
                  └────────────────────────┘
```

## Trial dir layout

`log-stream` owns this directory. Canonical 9-file layout, plus
markers and additions from other components:

```
runs/exp-<id>/trials/<id>/
├── trial.json            # spec + outcome (always present)
├── log.jsonl             # all evt.log
├── actions.jsonl         # all act.cmd
├── narration.jsonl       # swarm.narration.text + .numeric
├── annotations.jsonl     # evt.annotate (LLM CoT streams)
├── chunks.jsonl          # action chunks (when used)
├── plan_history.jsonl
├── llm_traces.jsonl
├── episode.h5            # per-tick proprio + action + qpos arrays (lazy)
│
├── bag/                  # rosbag2 dir (bag-recorder)
│   ├── metadata.yaml     # bag close marker
│   └── <bag>.db3.zstd    # compressed bag
├── bag.pid               # live recorder PID
├── bag.READY             # {ts, bag_size_b, topic_count, duration_s}
│
├── summary.md            # high-postmortem
├── proposal.md           # high-postmortem
├── proposal.diff         # high-postmortem
├── index.json            # episode-close + janitor (refreshed)
├── .hf_pushed            # push_and_prune phase 1
├── .hf_verified          # push_and_prune phase 2
└── .pruned               # push_and_prune phase 3
```

**Nothing else writes here directly**, except `bag-recorder`,
`high-postmortem`, and the janitor markers.

After a complete cycle the local footprint shrinks from ~hundreds-of-MB
to a few KB; full bundle stays on HF in
`<bot-color>/skill-<name>-episodes/exp-<id>/<trial-id>/`.

## `index.json` — LLM-parseable manifest

The durable local tombstone. Even after the janitor deletes the bag and
truncates jsonl sidecars, `index.json` remains so an LLM can audit
without HF round-trips.

```json
{
  "schema": "trial_index/v1",
  "trial_id":  "trial-001",
  "exp_id":    "demo",
  "skill":     "pick_block",
  "opened_ts": 1779083400.12,
  "closed_ts": 1779083425.78,
  "duration_s": 25.66,
  "outcome":   "success",
  "reason":    null,
  "bag":  { "ts": ..., "bag_size_b": 158234567, "topic_count": 10, "duration_s": 25.4 },
  "hdf5": { "path": "episode.h5", "size_b": 4823129 },
  "events": {
    "head":     [ { "ts": ..., "event": "...", "data": {...} }, ... ],   // first 5
    "failures": [ { "ts": ..., "event": "evt.attempt.failure", ... } ],  // first 10
    "tail":     [ { "ts": ..., "event": "...", "data": {...} }, ... ]    // last 10
  },
  "narration_excerpt": "...",   // first 800 chars
  "hf": {
    "pushed":   true,
    "verified": true,
    "commit_url": "https://huggingface.co/datasets/...",
    "repo_id":  "marswhite-bot/skill-pick_block-episodes",
    "path_in_repo": "exp-demo/trial-001",
    "ts": 1779087025.12
  },
  "written_ts": 1779087025.13
}
```

### When the index is (re)written

- `episode-close` writes it on `ctl.trial.stop`.
- `push_and_prune` refreshes after writing `.hf_pushed` and again after
  `.hf_verified`.
- Manually:

```sh
python3 -c "
from harness import trial_index
from pathlib import Path
trial_index.write_index(Path('~/.learning-harness/runs/exp-foo/trials/trial-001').expanduser())
"
```

### Reading the index from an LLM

```python
import json
from pathlib import Path
runs = Path("~/.learning-harness/runs").expanduser()
indices = sorted(runs.glob("exp-*/trials/*/index.json"))

pick_block = [json.load(p.open()) for p in indices
              if json.load(p.open()).get("skill") == "pick_block"]
n  = len(pick_block)
ok = sum(1 for ix in pick_block if ix.get("outcome") == "success")
print(f"pick_block: {ok}/{n} = {ok/n:.0%}")
```

### Why this exists (not redundant with trial.json)

- **`trial.json`** — spec + outcome from which the trial was driven.
  Small, immutable.
- **`index.json`** — digested *summary* (events digest, sizes, HF
  state, narration excerpt). Computed from the rest of the trial dir;
  refreshed as state evolves.
- **Sidecars + bag + h5** — raw evidence; large, possibly pruned after
  HF push.

**`index.json` is the one file an LLM should always read first.**

### Pruning policy

`index.json` is never pruned. After the janitor's prune phase deletes
the bag and h5 and truncates jsonl sidecars, `trial.json` +
`index.json` + `.hf_*` markers stay forever. ~5–20 KB per drained trial.

## bag-recorder

Bus-routed via `contracts/routes.yaml`:

```yaml
"ctl.trial.start": [ log-stream, bag-recorder ]                # spawns ros2 bag record
"ctl.trial.stop":  [ log-stream, bag-recorder,
                     high-postmortem, episode-close ]          # SIGINT → metadata → bag.READY
```

Default topics (override via `HARNESS_BAG_TOPICS`, comma list or
`__ALL__`):

```
/joint_states  /odom  /tf  /tf_static
/perception/target_pose  /perception/cloud_action  /arm/status
/mars/main_camera/left/image_raw  /mars/main_camera/right/image_raw  /mars/arm/image_raw
```

Compression: zstd file-mode by default; `HARNESS_BAG_COMPRESS=off` to
disable. Graceful skip with `bag.skipped reason=no_ros2` if `ros2` not
on PATH.

## episode-close

| Mode | Trigger | Behavior |
|---|---|---|
| **Deferred** (default) | `HARNESS_HF_PUSH_PER_TRIAL` unset/0 | Wait up to `HARNESS_EPISODE_WAIT_S` (5s) for postmortem + bag.READY → write `index.json` → narrate `push.deferred owner=janitor` → exit 0 |
| **Per-trial** | `HARNESS_HF_PUSH_PER_TRIAL=1` | Same finalize + immediate `upload_folder()`. Writes `.hf_pushed` so janitor short-circuits to verify+prune. |

## push_and_prune (the janitor leaf)

Per-tick lifecycle, idempotent across crashes/SIGTERM:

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
      → RUNNING

  elif no .hf_verified:
      HfApi().list_repo_files()        # confirm trial.json appears
      write .hf_verified
      refresh index.json

  elif require_confirm and not .pruned:
      delete bag/                                          # always
      delete episode.h5 if outcome != success              # successes keep h5
      truncate *.jsonl > 1 MB with tombstone line          # body is on HF
      write .pruned {freed_b, removed[]}
```

### Tree parameters

| Field | Default | Notes |
|---|---|---|
| `min_age_s` | `3600` | Only trials closed ≥ this old. |
| `max_per_tick` | `8` | Cap per tick to bound latency. |
| `require_confirm` | `true` | Must `.hf_verified` before pruning. **Always true in production.** |
| `dry_run` | `false` | Skip HF + delete; narrate only. |
| `delete_h5_on_failure` | `true` | Delete `episode.h5` for failure trials after verify. Successes keep h5 locally. |

### Marker files written per trial

| File | Writer | Meaning |
|---|---|---|
| `trial.json` | `log-stream` | Spec + outcome + timestamps |
| `bag.pid` | `bag-recorder.start` | Live recorder PID |
| `bag.READY` | `bag-recorder.stop` | `{bag_size_b, topic_count, duration_s}` |
| `index.json` | `episode-close` + janitor | LLM-parseable manifest |
| `.hf_pushed` | janitor phase 1 (or episode-close per-trial mode) | `{commit_url, repo_id, path_in_repo, ts}` |
| `.hf_verified` | janitor phase 2 | Confirms read-back |
| `.pruned` | janitor phase 3 | `{freed_b, removed[]}` |
| `episode.h5` | `log-stream` (lazy on first obs.*) | Kept on success, pruned on failure |
| `bag/` | `bag-recorder` | Pruned after `.hf_verified` |

## HuggingFace repo naming

```
${HARNESS_HF_NAMESPACE:-marswhite-bot}/skill-<skill-name>-episodes
                                       └─ from trial.json.spec.skill
```

One repo per skill. Each commit covers one trial. Bundles live at
`exp-<id>/<trial-id>/` inside the repo. Override:
- `HARNESS_HF_NAMESPACE=mylab`
- `HF_REPO_OVERRIDE=mylab/all-trials` (force one shared repo for everything)

## Running the janitor manually

```sh
python3 -c "
from harness.bt_compile import compile_tree, TickCtx
from pathlib import Path
tree = {'version':1,'tree_id':'manual-drain',
  'root':{'type':'push_and_prune','name':'drain',
    'min_age_s': 0,
    'max_per_tick': 32,
    'require_confirm': True,
    'dry_run': False,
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
trial_files = [f for f in files if f.startswith("exp-foo/trial-001/")]
local = hf_hub_download(repo_id="marswhite-bot/skill-pick_block-episodes",
                        filename="exp-foo/trial-001/bag/<...>.db3.zstd",
                        repo_type="dataset")
```

## Disk-pressure safety

The janitor never deletes a bag (or any heavy file) unless
`.hf_verified` exists. So if HF is unreachable, the janitor harmlessly
accumulates `.hf_pushed`-but-not-verified state and stops pruning.
Disk fills slowly under those conditions, but no data is lost. Monitor
via `evt.log` `janitor.cycle.done` events.

## What does NOT push to HF

- `state/secrets/` (gitignored, never in trial dirs).
- `pylib/` (harness infra, not trial data).
- `runs/oe/` / `runs/openevolve/` (different push path — `harness oe`).
- Anything outside `runs/exp-*/trials/`.

## Harvest subtree

`learning-harness/subtrees/harvest.json` ticks alongside the trial loop
and janitor:

```
retry(n=1_000_000):
  sequence:
    wait_seconds 900               # every 15 minutes
    bus_emit harvest.cycle.start
    skill data-harvester local     # extract crops + grasps from .hf_verified trials
    skill vlm-labeler label        # send queue through Haiku vision
    bus_emit harvest.cycle.done
```

15-min cadence is intentionally faster than the janitor's hourly so
harvest completes before the bag is pruned. Both skills are idempotent.

### data-harvester

For every trial dir with `.hf_verified AND not .harvested`:

| Stream | Source | Filter | Output |
|---|---|---|---|
| **YOLO crops** | rosbag image topics + `log.jsonl` `obs.vision.*` | every detection in every vision frame | `datasets/yolo-queue/<trial-id>/<id>.jpg` + sidecar `<id>.json` |
| **Grasp samples** | wrist-cam @ grasp moment + arm pose | `outcome=success` AND `skill ∈ HARNESS_GRASP_SKILLS` | `datasets/grasp-queue/<trial-id>/{grasp.json, wrist.jpg}` |

Grasp moment: latest `evt.attempt.success` event, fallback `closed_ts - 0.2s`. Writes `.harvested` marker.

Two modes:

```sh
python3 ~/skills/data-harvester/skill.py local              # this bot's runs/
python3 ~/skills/data-harvester/skill.py hf                 # cross-bot (partial — v2)
python3 ~/skills/data-harvester/skill.py status             # queue depth + state
```

### vlm-labeler

Each call drains up to `--max-per-tick` (default 32):

1. Read crop + sidecar (carries upstream YOLO class hint).
2. Send to Claude Haiku 4.5 with `image_input` + forced `emit_label`
   tool. Output: `canonical_class`, `descriptive_label`, `confidence`,
   `rationale`.
3. Write `<base>.label.json`.
4. **Promote**: copy crop to
   `datasets/yolo-<color>/images/{train|val}/`, write YOLO label
   (`cls cx cy w h`; bbox `0.5 0.5 1.0 1.0` because v1 treats each crop
   as full-frame).
5. Update `classes.json` + regenerate `data.yaml`.

Prompt caching: system + tool schema stable across crops; per-request
cost is mostly the image bytes + ~50 tokens output.

```sh
python3 ~/skills/vlm-labeler/skill.py label                 # default
python3 ~/skills/vlm-labeler/skill.py promote               # re-promote pass
python3 ~/skills/vlm-labeler/skill.py status
```

## YOLO dataset format

After enough crops, `datasets/yolo-marswhite/` is a turnkey ultralytics set:

```
datasets/yolo-marswhite/
├── data.yaml                  # auto-generated
├── classes.json               # canonical_class → numeric id
├── images/{train,val}/<trial-id>__<det-id>.jpg
└── labels/{train,val}/<trial-id>__<det-id>.txt
```

```sh
pip install ultralytics
yolo task=detect train data=~/.learning-harness/datasets/yolo-marswhite/data.yaml \
                  model=yolo11s.pt epochs=50 imgsz=640
```

## Grasp dataset format

```
datasets/grasp-queue/<trial-id>/
├── grasp.json   # {skill, color, grasp_ts, target_pose, image_topic, image_path}
└── wrist.jpg
```

Future `grasp-model-train` skill: image → 6-DOF grasp pose. Not yet
implemented.

## LeRobot / Groot fine-tune target

NVIDIA's Groot N1 consumes the HuggingFace LeRobot dataset format.
Planned schema:

```
datasets/lerobot-marswhite/
├── meta/info.json             # episode count, fps, action_dim, ...
├── data/chunk-000/
│   └── episode_000000.parquet # one row per tick
└── videos/chunk-000/observation.images.cam_high/
    └── episode_000000.mp4
```

Build path:

1. `episode.h5` has per-tick `action_vec`, `qpos`, `qvel`, image paths
2. Rosbag has camera streams
3. `lerobot-builder` skill (not yet written) joins these into
   parquet+mp4
4. Push to `${NS}/lerobot-marswhite`
5. Fine-tune with `groot/finetune` from NVIDIA

## Pushing aggregated datasets

Different from per-trial bundle push (which the janitor owns):

```sh
huggingface-cli upload marswhite-bot/yolo-marswhite \
  ~/.learning-harness/datasets/yolo-marswhite --repo-type=dataset

huggingface-cli upload marswhite-bot/grasp-marswhite \
  ~/.learning-harness/datasets/grasp-marswhite --repo-type=dataset
```

A future `dataset-push` BT leaf is planned.

## Status today

| Piece | Status |
|---|---|
| Trial dirs accumulating with bag + sidecars + index.json | real |
| `data-harvester local` | real — needs real bag to validate rosbag2_py extraction |
| `data-harvester hf` | partial — lists peer repos; pull+extract v2 |
| `vlm-labeler` Haiku 4.5 | real |
| YOLO format promotion | real (bbox is full-frame in v1) |
| Grasp moment heuristic | real, untested without success trials |
| `data.yaml` + `classes.json` taxonomy | real, auto-grows |
| BT subtree wiring | real (root.json 4-sibling parallel) |
| LeRobot/Groot dataset builder | not yet built |
| Aggregated-dataset push to HF | manual — use `huggingface-cli upload` |

## Bootstrap timeline

Whole pipeline is **dormant by design** until trials produce data.
Today (no real trials): harvest cycles tick every 15 min, narrate
`harvest.done processed=0`. Disk cost: zero.

When a real trial runs:

1. Trial closes → trial dir written, index.json, bag, postmortem
2. ~1 h later → janitor pushes to HF, writes `.hf_verified`
3. ~15 min after → harvest picks it up; crops → `yolo-queue/`
4. Same tick → vlm-labeler drains the queue → `yolo-marswhite/`

End-to-end ~1h15m by default. Accelerate during testing:

- Drop `subtrees/harvest.json` `wait_seconds` 900 → 30 (15s gate)
- Drop `subtrees/janitor.json` `wait_seconds` 3600 → 60 and
  `push_and_prune.min_age_s` to 30
- `HARNESS_HF_PUSH_PER_TRIAL=1` so episode-close pushes immediately

First labeled YOLO sample then lands within ~2 min of trial close.
