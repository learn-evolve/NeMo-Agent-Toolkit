# `index.json` — the LLM-parseable trial manifest

Every trial that runs to close ends with an `index.json` written by `episode-close` and refreshed by the janitor after each phase transition. **This is the durable local tombstone**: even after the janitor deletes the bag and truncates jsonl sidecars, `index.json` remains so an LLM can audit the trial without round-tripping to HF.

## Where

`runs/exp-<exp_id>/trials/<trial_id>/index.json`

## Schema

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
  "bag": {
    "ts":         1779083426.05,
    "bag_size_b": 158234567,
    "topic_count": 10,
    "duration_s": 25.4
  },
  "hdf5": {
    "path":   "episode.h5",
    "size_b": 4823129
  },
  "events": {
    "head": [
      { "ts": ..., "event": "log.stream.trial_open", "data": {...} },
      { "ts": ..., "event": "skill.start", "data": {...} },
      { "ts": ..., "event": "act.cmd.first", "data": {...} },
      { "ts": ..., "event": "...", "data": {...} },
      { "ts": ..., "event": "...", "data": {...} }
    ],
    "failures": [
      { "ts": ..., "event": "evt.attempt.failure", "data": {"reason": "grasp_slipped"} }
    ],
    "tail": [
      { "ts": ..., "event": "trial.stop", "data": {"outcome": "success"} },
      { "ts": ..., "event": "..." }
    ]
  },
  "narration_excerpt": "[mid-corrector trial=trial-001] tick loop start hz=2.0\n[mid-corrector trial=trial-001] metric corrector.tick_latency_ms=0.04\n...",
  "hf": {
    "pushed":   true,
    "verified": true,
    "commit_url": "https://huggingface.co/datasets/marswhite-bot/skill-pick_block-episodes/commit/abc123",
    "repo_id":  "marswhite-bot/skill-pick_block-episodes",
    "path_in_repo": "exp-demo/trial-001",
    "ts": 1779087025.12
  },
  "written_ts": 1779087025.13
}
```

## Field reference

| Field | Type | When populated |
|---|---|---|
| `schema` | `"trial_index/v1"` | Always. Bump on incompatible changes. |
| `trial_id` | string | From `trial.json.spec.trial_id` (falls back to dir name). |
| `exp_id` | string | From `trial.json.spec.exp_id`. |
| `skill` | string | From `trial.json.spec.skill` — which skill the trial was about. |
| `opened_ts`, `closed_ts` | float (epoch) | From `trial.json`. |
| `duration_s` | float | `closed_ts - opened_ts`, rounded to ms. Null if either timestamp missing. |
| `outcome` | `"success" | "failure" | "abort" | null` | From `trial.json.result.outcome`. |
| `reason` | string | From `trial.json.result.reason` if outcome != success. |
| `bag` | object \| null | Parsed from `bag.READY` if bag-recorder ran. `null` if bag was skipped (no ros2, disabled, or never started). |
| `hdf5` | object \| null | Present if `episode.h5` is on disk. `null` if h5 wasn't written or was pruned. |
| `events.head` | list[≤5] | First 5 lines of `log.jsonl`. |
| `events.failures` | list[≤10] | First 10 lines from `log.jsonl` whose `event` field contains `"failure"`, `"rejected"`, or `"invalid"`. |
| `events.tail` | list[≤10] | Last 10 lines of `log.jsonl`. |
| `narration_excerpt` | string (≤800 chars) | First 800 chars of `narration.jsonl`. |
| `hf.pushed` | bool | True if `.hf_pushed` marker exists. |
| `hf.verified` | bool | True if `.hf_verified` marker exists. |
| `hf.commit_url`, `hf.repo_id`, `hf.path_in_repo` | string | Populated when push succeeds. |
| `written_ts` | float | `time.time()` at the moment `write_index` ran. Use to detect a stale index. |

## When the index is (re)written

- `episode-close` writes it on `ctl.trial.stop` (always — both deferred and per-trial modes).
- `push_and_prune` refreshes it after writing `.hf_pushed` and again after `.hf_verified` (so the `hf` block reflects current state).
- You can write it manually at any time:

```sh
python3 -c "
from harness import trial_index
from pathlib import Path
trial_index.write_index(Path('/home/jetson1/.learning-harness/runs/exp-foo/trials/trial-001'))
"
```

Re-running is safe — it just recomputes from current disk state.

## Reading the index from an LLM

The index is designed so an LLM can `glob` for all `index.json` under `runs/` and reason about the experiment in one shot:

```python
import json
from pathlib import Path
runs = Path("/home/jetson1/.learning-harness/runs")
indices = sorted(runs.glob("exp-*/trials/*/index.json"))

# Filter to one skill's trials
pick_block = [json.load(p.open()) for p in indices
              if json.load(p.open()).get("skill") == "pick_block"]

# Compute success rate
n = len(pick_block)
ok = sum(1 for ix in pick_block if ix.get("outcome") == "success")
print(f"pick_block: {ok}/{n} = {ok/n:.0%} success rate")

# Find the failure reasons
fails = [(ix["trial_id"], (ix.get("reason") or "").strip())
         for ix in pick_block if ix.get("outcome") == "failure"]
for tid, reason in fails:
    print(f"  {tid}: {reason}")
```

## Finding all indexed trials

```python
from harness import trial_index
from pathlib import Path
dirs = trial_index.find_indexed_trials(Path("/home/jetson1/.learning-harness/runs"))
for d in dirs:
    print(d)
```

Each entry is a trial dir that has produced an index — i.e., a finalized trial.

## Why this exists (not redundant with trial.json)

- **`trial.json`** is the spec + outcome the trial was driven from. Small, immutable.
- **`index.json`** is the digested *summary*: events digest, sizes, HF state, narration excerpt. Computed from the rest of the trial dir. Refreshed as state evolves (push → verify → prune).
- **The sidecars + bag + h5** are the raw evidence — large, possibly pruned locally after HF push.

The index is the **one file an LLM should always read first** when reasoning about a trial. It points to everything else.

## Pruning policy

`index.json` is never pruned. Even after the janitor's prune phase deletes the bag and h5 and truncates jsonl sidecars, `trial.json` + `index.json` + `.hf_*` markers stay forever. Disk cost per drained trial is ~5–20 KB.
