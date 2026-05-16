# 39. Hugging Face dataset & model schema

What gets pushed, how it's structured, and how training consumes it.

### 39.1 Per-skill datasets — two repos

**(a) Episodes repo** (raw trajectories + sidecars): `innate-inc/skill-<name>-episodes`

```
README.md                            # auto-generated; describes coverage + revisions
dataset_info.json
splits/
  train/
    metadata.parquet                 # one row per ATTEMPT (incl. failures)
    episodes/
      exp-<id>/<trial>/canonical.h5  # best-attempt trajectory (training-ready)
      exp-<id>/<trial>/attempts/<n>.h5
      exp-<id>/<trial>/attempts/<n>.sidecars.tar.gz
  eval/
    metadata.parquet
    episodes/...
```

`metadata.parquet` columns:

```
exp_id              str
skill               str
skill_version       str        # git sha of innate-os HEAD when written
bot_id              str
trial_slot          int
attempt             int
is_canonical        bool       # the best-attempt the .h5 belongs to
outcome             str        # success | failure_<kind> | timeout
outcome_reason      str|null
strategy            str
duration_s          float
ticks               int
peer_present        bool
peer_bot_id         str|null
peer_narrations     int
fast_llm_residuals  int
plan_id             str
plan_version_count  int        # how many plan versions during this attempt
interrupt_count     int
conditions_json     str        # serialized TrialSpec.conditions
canonical_h5_path   str
sidecars_tar_path   str
created_at          timestamp
hf_revision         str        # the dataset revision when this row was committed
```

**(b) SFT repo** (training-ready (prompt, completion) for the fast LLM): `innate-inc/skill-<name>-sft`

```
README.md
train.parquet
eval.parquet
prompts/
  worker.v1.j2                       # the template used to build the prompt
  watcher.v1.j2
```

`train.parquet` columns:

```
template_id         str        # e.g. "worker.v1"
prompt              str        # the filled prompt
completion          str        # the gold action JSON
weight              float      # higher for refined successes; lower for borderline keepers
source_exp_id       str
source_trial        int
source_attempt      int
source_tick         int
peer_consumed       bool
outcome             str        # success | near_miss
strategy            str
```

### 39.2 Per-bot orchestrator model repo

`innate-inc/orchestrator-<bot>-<skill>-lora` (per-skill LoRA adapters):

```
README.md
adapter_config.json
adapter_model.safetensors
training_run.json                    # config used to train this revision
eval/
  ab_results.json                    # promotion-gate results (§17.4)
```

One HF revision per LoRA. Active revision tracked in `state/active_adapter.json` on each bot.

### 39.3 Push policy

Defaults from `.env`:

- `HARNESS_HF_PUSH=0` → dry-run; harness writes the parquet locally to `runs/<exp>/hf_staging/` but never uploads.
- `HARNESS_HF_PUSH=1` → upload after each experiment batch.
- All visibility = `private` until `HARNESS_HF_VISIBILITY=public` set explicitly.

What's gated:

| Artifact                          | Push when                                              |
| --------------------------------- | ------------------------------------------------------ |
| Episodes (canonical + attempts)   | always at exp end (under `HARNESS_HF_PUSH=1`)          |
| SFT parquet                       | when consolidator marks the exp "publishable" (success-rate threshold met) |
| LoRA adapter                      | when A/B promotion succeeds                            |
| Videos / rosbags                  | only for `is_canonical=true` rows                      |

### 39.4 Local staging

`runs/<exp>/hf_staging/` is the upload directory. Contents are constructed from the trial outputs (no copy — symlink where possible). `harness log push <run_id>` does:

```
1. Validate metadata.parquet against schema (msgspec/pydantic).
2. Compute SHA of every file going up.
3. huggingface_hub.upload_folder(path, repo_id, repo_type, commit_message="exp-…")
4. On success, record hf_revision back into local state/experiments.sqlite.
5. Update the local active_revision pointer.
```

Idempotent: re-running upload with the same exp_id is a no-op (commit message dedup).

### 39.5 Training consumption

Externally (e.g., on RunPod for ACT, or wherever we LoRA-train):

```python
from datasets import load_dataset
d = load_dataset("innate-inc/skill-pick_socks-episodes",
                 split="train",
                 revision="exp-20260516T201030Z")
# Filter to successes for ACT training
successes = d.filter(lambda x: x["outcome"] == "success" and x["is_canonical"])
```

For SFT:

```python
sft = load_dataset("innate-inc/skill-pick_socks-sft", split="train")
# prompt → completion pairs already prepared
```

### 39.6 What stays local (never pushed)

- `state/secrets/` — obvious.
- `state/experiments.sqlite` — local ledger; the parquet *is* the published ledger.
- `runs/<exp>/log.jsonl` — too noisy. Aggregated metrics are in the parquet.
- `ipc/*/archive/` — internal handoff records.
- The full LLM trace for cheap-mode trials (sampled subset published).

---

