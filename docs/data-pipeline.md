# Data Pipeline

## Trial Layout

Trial artifacts live under:

```text
/home/jetson1/.learning-harness/runs/<experiment>/trials/<trial-id>/
```

Common files:

| File | Purpose |
| --- | --- |
| `trial.json` | Trial spec, timestamps, outcome, reason |
| `episode.h5` | Compact array/frame training artifact |
| `log.jsonl` | Event log sidecar |
| `actions.jsonl` | Action stream sidecar |
| `bus_events.jsonl` | Redis bus event sidecar |
| `dialogue.jsonl` | Human/agent dialogue |
| `scene.jsonl` | Scene and VLM summaries |
| `narration.jsonl` | Robot narration/progress |
| `annotations.jsonl` | Human/model annotations |
| `plan_history.jsonl` | Plan and amend history |
| `chunks.jsonl` | Chunked action records |
| `bag/` | Rosbag replay/debug data |
| `bag.READY` | Bag completion marker |
| `index.json` | LLM-readable trial manifest |
| `episode.validation.json` | Validation result |
| `summary.md` | Postmortem summary when produced |
| `proposal.md` | Proposed fix when produced |
| `proposal.diff` | Patch proposal when produced |

Not every trial has every file. `index.json` is the best first read because it
summarizes the rest.

## Indexing

`pylib/harness/trial_index.py` writes `index.json`. It summarizes:

- trial id, experiment id, skill, timestamps,
- outcome and reason,
- bag summary,
- HDF5 size,
- event head/tail/failure digest,
- narration excerpt,
- HF pushed/verified markers.

Run from Python:

```python
from pathlib import Path
from harness.trial_index import write_index

write_index(Path("/home/jetson1/.learning-harness/runs/.../trials/..."))
```

## Event Streams

The harness treats JSONL sidecars as the training/debug record. Relevant Redis
families:

- `ctl.trial.*` for lifecycle,
- `ctl.task.*` for task commands and completion,
- `ctl.voice.*` and `evt.voice.*` for dialogue,
- `evt.log` and `evt.annotate` for structured runtime events,
- `obs.*` for bridged robot observations,
- `act.*` for action records,
- `swarm.narration.*` for narration text/metrics.

Rosbag is replay/debug data. It is useful for Foxglove, sensor inspection, and
offline reproduction, but it is not the only training artifact.

## Validation and Push

The expected durable path is:

1. Trial opens and sidecars begin.
2. Trial stops and sidecars flush.
3. `episode-close` writes/validates primary artifacts.
4. `trial_index.write_index()` refreshes `index.json`.
5. Optional HF upload pushes the trial.
6. `.hf_verified` marks read-back success.
7. Janitor/prune removes heavy local files only after validation and upload.

Never prune the only local copy before validation and verified upload.

## OpenEvolve Outputs

OpenEvolve outputs are not trials. They live under:

```text
/home/jetson1/.learning-harness/runs/oe/<project>/<timestamp>/
```

OE projects generate evolved markdown/program artifacts and metrics. A wrapper
skill or human review step decides whether any result becomes a BT, prompt, or
patch.

## Harvesting

Harvesters should read finalized trial directories and prefer `index.json`
plus validated sidecars. If HF verification is required for a workflow, gate on
`.hf_verified`; otherwise local validated trials are enough for local dataset
queues.
