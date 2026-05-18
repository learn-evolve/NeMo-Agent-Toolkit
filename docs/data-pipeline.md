# Data pipeline — harvest, label, train

End-to-end: how trial data becomes a YOLO fine-tune set, a grasp-pose dataset, and (eventually) a LeRobot dataset for Groot fine-tuning.

## The flow in one diagram

```
                       ┌────────────────────────┐
                       │  trial runs            │
                       │  ─ obs_bridge → bus    │
                       │  ─ log-stream writes   │
                       │    log.jsonl,          │
                       │    episode.h5,         │
                       │    actions.jsonl       │
                       │  ─ bag-recorder writes │
                       │    bag/ (rosbag2)      │
                       └───────────┬────────────┘
                                   │ ctl.trial.stop
                                   ▼
                       ┌────────────────────────┐
                       │  episode-close         │  writes index.json,
                       │                        │  narrates "deferred owner=janitor"
                       └───────────┬────────────┘
                                   │
                                   │ ~1 hour later
                                   ▼
                       ┌────────────────────────┐
                       │  janitor.push_and_prune│  uploads full trial dir to HF
                       │                        │  writes .hf_pushed → verify
                       │                        │  → .hf_verified
                       └───────────┬────────────┘
                                   │
                          ┌────────┴────────┐
                          │                 │
              ~15 min     ▼                 ▼  ~1h after .hf_verified
                          ┌─ harvest ─────────┐  ┌─ janitor prune phase ──┐
                          │  data-harvester   │  │ delete bag/, h5 on     │
                          │   ↓               │  │ failure, truncate      │
                          │  rosbag → crops   │  │ large *.jsonl          │
                          │   ↓               │  └────────────────────────┘
                          │  datasets/        │
                          │   yolo-queue/     │
                          │   grasp-queue/    │
                          └─────┬─────────────┘
                                ▼
                          ┌─ harvest ──────────────┐
                          │  vlm-labeler           │  Haiku 4.5 vision call per crop
                          │   ↓                    │  forced tool emit_label
                          │  datasets/             │
                          │   yolo-<color>/        │  YOLO training format
                          │     images/{train,val} │  + classes.json + data.yaml
                          │     labels/{train,val} │
                          └─────┬──────────────────┘
                                ▼
                          ┌─ (manual / scheduled) ─┐
                          │  push to HF            │
                          │  ${NS}/yolo-<color>    │
                          │  ${NS}/grasp-<color>   │
                          │  ${NS}/lerobot-<color> │
                          └─────┬──────────────────┘
                                ▼
                          ┌─ training ─────────────┐
                          │  YOLO fine-tune        │  ultralytics yolo train data=data.yaml
                          │  Grasp model train     │  custom
                          │  Groot N1 fine-tune    │  LeRobot dataset → groot/finetune
                          └────────────────────────┘
```

## The harvest subtree, on the wall clock

`learning-harness/subtrees/harvest.json` ticks alongside the trial loop and janitor:

```
retry(n=1_000_000):
  sequence:
    wait_seconds 900               # every 15 minutes
    bus_emit harvest.cycle.start
    skill data-harvester local     # extract crops + grasps from .hf_verified trials
    skill vlm-labeler label         # send queue through Haiku vision
    bus_emit harvest.cycle.done
```

15-min cadence is intentionally *faster* than the janitor's hourly cycle so harvest completes before the bag gets pruned. If a particular bag is huge (>5 GB), harvest may not finish in 15 min; both skills are idempotent so partial progress accumulates.

## What the data-harvester does

For every trial dir with `.hf_verified AND not .harvested`:

| Stream | Source | Filter | Output |
|---|---|---|---|
| **YOLO crops** | rosbag image topics + `log.jsonl` `obs.vision.*` entries | every detection in every vision frame | `datasets/yolo-queue/<trial-id>/<id>.jpg` + `<id>.json` (bbox, yolo_class, score) |
| **Grasp samples** | wrist-cam image @ grasp moment + arm pose | `outcome=success` AND `skill ∈ HARNESS_GRASP_SKILLS` | `datasets/grasp-queue/<trial-id>/grasp.json` + `wrist.jpg` |

Grasp moment heuristic: latest `evt.attempt.success` event in `log.jsonl`, fallback `closed_ts - 0.2s`.

Marker file `.harvested` written into the trial dir with `{ts, yolo_samples, grasp_samples}`. Idempotent — re-runs skip already-harvested trials.

Two modes:

```sh
python3 ~/skills/data-harvester/skill.py local              # this bot's runs/
python3 ~/skills/data-harvester/skill.py hf                 # cross-bot via HARNESS_PEER_HF_NAMESPACE
python3 ~/skills/data-harvester/skill.py status             # queue depth + state
```

The `hf` mode is partially implemented — it lists peer repos but doesn't yet download + extract. Spec is real, plumbing waits for an actual peer to test against.

## What the vlm-labeler does

Each call drains up to `--max-per-tick` (default 32) crops:

1. Read crop + sidecar (carries upstream YOLO class as a hint).
2. Send to Claude Haiku 4.5 with `image_input` + a forced `emit_label` tool. Tool inputs: `canonical_class`, `descriptive_label`, `confidence`, `rationale`.
3. Write `<base>.label.json` with the tool output + usage stats (cache_read_input_tokens watched).
4. **Promote** immediately: copy crop to `datasets/yolo-<color>/images/{train|val}/`, write YOLO label `cls cx cy w h` (cls from `classes.json`, bbox `0.5 0.5 1.0 1.0` because v1 treats each crop as full-frame).
5. Update `classes.json` + regenerate `data.yaml`.

Prompt caching: system prompt + tool schema are stable across crops, so per-request cost is mostly the image bytes + ~50 tokens output. Haiku 4.5 + cache makes this roughly free at scale.

```sh
python3 ~/skills/vlm-labeler/skill.py label                 # default
python3 ~/skills/vlm-labeler/skill.py promote               # re-run promote pass (after taxonomy edits)
python3 ~/skills/vlm-labeler/skill.py status
```

## YOLO dataset format

After labeling enough crops, `datasets/yolo-marswhite/` is a turnkey ultralytics training set:

```
datasets/yolo-marswhite/
├── data.yaml                # auto-generated; never hand-edit
├── classes.json             # canonical_class → numeric id
├── images/
│   ├── train/<trial-id>__<det-id>.jpg
│   └── val/<trial-id>__<det-id>.jpg
└── labels/
    ├── train/<trial-id>__<det-id>.txt
    └── val/<trial-id>__<det-id>.txt
```

Train with:

```sh
pip install ultralytics
yolo task=detect train data=~/.learning-harness/datasets/yolo-marswhite/data.yaml \
                  model=yolo11s.pt epochs=50 imgsz=640
```

## Grasp dataset format

```
datasets/grasp-queue/<trial-id>/
├── grasp.json           # {skill, color, grasp_ts, target_pose, image_topic, image_path}
└── wrist.jpg            # frame at grasp_ts from wrist camera
```

For a successful trial:
```json
{
  "trial_id": "demo-0007",
  "skill": "pick_block",
  "outcome": "success",
  "grasp_ts": 1779083425.21,
  "image_topic": "/mars/arm/image_raw",
  "image_path": "wrist.jpg",
  "target_pose": {"position": {"x": 0.31, "y": 0.04, "z": 0.18},
                   "orientation": {"x": 0, "y": 0, "z": 0, "w": 1},
                   "frame_id": "base_link"},
  "spec_color": "red"
}
```

A future `grasp-model-train` skill will produce a regression model from this: image → 6-DOF grasp pose. Not yet implemented.

## LeRobot / Groot fine-tune target

NVIDIA's Groot N1 consumes the HuggingFace LeRobot dataset format. Target schema (planned, not yet generated):

```
datasets/lerobot-marswhite/
├── meta/
│   └── info.json                # episode count, fps, action_dim, state_dim, camera list
├── data/chunk-000/
│   └── episode_000000.parquet   # one row per tick: action[N], state[M], obs.images.cam_high
└── videos/chunk-000/
    └── observation.images.cam_high/
        └── episode_000000.mp4
```

The build path:

1. `episode.h5` already has per-tick `action_vec`, `qpos`, `qvel`, image paths
2. Rosbag has the camera streams
3. `lerobot-builder` skill (not yet written) joins these into the parquet+mp4 shape
4. Push to `${NS}/lerobot-marswhite` as a HF dataset commit
5. Fine-tune with `groot/finetune` from NVIDIA's repo

## Pushing aggregated datasets to HuggingFace

Different from the per-trial bundle push (which the janitor owns). For the aggregated datasets:

```sh
# Push the YOLO fine-tune dataset
huggingface-cli upload marswhite-bot/yolo-marswhite \
  ~/.learning-harness/datasets/yolo-marswhite --repo-type=dataset

# Push grasp samples
huggingface-cli upload marswhite-bot/grasp-marswhite \
  ~/.learning-harness/datasets/grasp-marswhite --repo-type=dataset
```

Or via a future `dataset-push` BT leaf (planned). The per-trial push (`janitor.push_and_prune`) is for raw evidence; the aggregated push is for training-ready data.

## What's real today vs. stub

| Piece | Status |
|---|---|
| Trial dirs accumulating with bag + sidecars + index.json | **real** (works the moment a trial runs) |
| `data-harvester local` mode | **real** — needs a real bag to validate the rosbag2_py extraction path |
| `data-harvester hf` mode | **partial** — lists peer repos; per-trial pull + extract is v2 |
| `vlm-labeler` Claude Haiku 4.5 vision call | **real** |
| YOLO format promotion | **real** — bbox is full-frame (crop-only) in v1; v2 keeps the original frame + the bbox |
| Grasp moment heuristic | **real** but untested without success trials |
| `data.yaml` + `classes.json` taxonomy | **real**, auto-grows |
| BT subtree wiring | **real** — root.json has the 4-sibling parallel |
| LeRobot/Groot dataset builder | **not yet built** |
| Aggregated-dataset push to HF (yolo-<color>, grasp-<color>) | **manual** — no skill yet, use `huggingface-cli upload` |

## How to bootstrap when nothing is in `runs/` yet

The whole pipeline is **dormant by design** until trials produce data. Today (no real trials):

- harvest cycles tick every 15 min, narrate `harvest.cycle.start`, find 0 candidates (no trials have `.hf_verified`), narrate `harvest.done processed=0`
- vlm-labeler narrates `vlm: queue empty`
- Disk cost: zero

When you run a real trial:

1. Trial closes → log-stream writes the trial dir, bag-recorder writes the bag, episode-close writes index.json
2. ~1 hour later → janitor pushes to HF, writes `.hf_verified`
3. ~15 min later → harvest cycle picks it up; crops land in `yolo-queue/`
4. Same tick → vlm-labeler drains the queue and promotes into `yolo-marswhite/`

So a complete first-trial-to-fine-tune-set takes ~1h15m by default. To accelerate during testing:

- Drop `subtrees/harvest.json#root.child.children[0].seconds` from 900 to 30 (15s gate)
- Drop `subtrees/janitor.json#...wait_seconds` to 60 and `push_and_prune.min_age_s` to 30
- Set `HARNESS_HF_PUSH_PER_TRIAL=1` so episode-close pushes immediately

Then the first labeled YOLO sample lands within ~2 min of trial close.

## Env vars

| Var | Default | What |
|---|---|---|
| `HARNESS_DATASETS_ROOT` | `~/.learning-harness/datasets` | Override for testing. |
| `HARNESS_BOT_COLOR` | `marswhite` | Selects output subdirs `yolo-<color>`, `grasp-<color>`, `lerobot-<color>`. |
| `HARNESS_GRASP_SKILLS` | `pick_block,pick_socks` | Which skills' successes produce grasp samples. |
| `HARNESS_HARVEST_MAX_PER_TICK` | `8` | Cap on trials processed per harvester tick. |
| `HARNESS_VLM_MODEL` | `claude-haiku-4-5-20251001` | VLM labeler's model. |
| `HARNESS_VLM_MAX_PER_TICK` | `32` | Cap on crops labeled per labeler tick. |
| `HARNESS_PEER_HF_NAMESPACE` | unset | Enables cross-bot HF harvesting (still v2). |
