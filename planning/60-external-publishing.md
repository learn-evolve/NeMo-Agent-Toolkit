# 10. External publishing (W&B / HF / rosbag storage)

### 10.1 Weights & Biases

- One W&B run per **experiment batch** (50 trials).
- Project: `innate-evolution`, run name: `<skill>/<exp_id>`.
- Logged per trial: outcome, duration_s, replan_count, metrics from TrialResult, link to video.
- Logged once per run: success_rate, plan.json, consolidator summary, baseline diff, checkpoint id.
- Optional: a W&B Table of episodes with video columns (cap at 1 GiB per run).
- Key: `~/.learning-harness/state/secrets/wandb.txt`. Lazy import; if absent, `wandb_sink` becomes a no-op.

### 10.2 Hugging Face

Two artifacts per consolidated skill version:

- **Dataset:** `innate-inc/skill-<name>` — versioned. New revision per `exp_id` that passes consolidation. Contains: `episodes/*.h5`, `metadata.json`, `trial_results.parquet`, `success.json`.
- **Model:** `innate-inc/skill-<name>-act` — new revision per training run that downloads a checkpoint. Contains: `act_policy_step_*.pth`, `dataset_stats.pt`, `metadata.json`.

Push only when:
- consolidator marks the run "publishable" (success_rate ≥ threshold), and
- a human-set `HARNESS_HF_PUSH=1` env flag is true (safety against accidental publish).

### 10.3 Rosbags

- One `.mcap` per trial, recorded by the bridge alongside the .h5.
- Upload destination is configurable: B2 / S3 / HF LFS (default: B2 if creds present; otherwise local archive).
- Push happens asynchronously after the trial; the trial's `TrialResult.rosbag_path` records the eventual URL (or local path if upload is deferred / disabled).
- Size budget: per-trial bag capped at 500 MiB (configurable). Cameras may downsample to 5 Hz in the bag (separate from the 10 Hz obs stream).

### 10.4 Index

`state/experiments.sqlite` is the local ledger: one row per trial with columns `(exp_id, trial_id, skill, version, outcome, duration_s, episode_path, rosbag_url, wandb_url)`. Drives `harness exp list`, `harness exp show`, and the consolidator.

---

