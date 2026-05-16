# 30. Failure-dominated learning (most trials will fail)

Assumption: first 1000 trials are ~80% failures. The harness has to thrive on this.

### 30.1 Failure taxonomy (auto-classified at trial close)

```
outcome:
  success
  failure:
    timeout                  — wall-clock cap hit; no progress predicate fired
    no_progress              — metric stagnated > 5 s
    safety_retreat           — envelope aborted action
    self_collision_near      — distance < 5 cm to capsule
    joint_limit_hit          — soft stop crossed
    cord_overwrap            — cord_state.wrap > abort_thresh
    object_lost              — VLM/track loss after acquisition
    object_never_acquired    — never satisfied "object_visible" predicate
    peer_aborted             — watcher emitted abort
    executor_down            — fast LLM crashed or hard-late
    bridge_stalled           — > 100 ms obs gap > 2 s
    user_aborted             — directive
    exception                — uncaught
```

Classifier: deterministic when possible (timeouts, joint hits, cord aborts, exceptions). Ambiguous cases (object_lost vs no_progress) go to **Claude-Haiku** in a batch (cheap; one call per ~20 trials).

Every trial gets exactly one outcome label. Stored in TrialResult; used everywhere downstream.

### 30.2 Near-miss detection

The most valuable failures are **near-misses**: success predicate almost fired. Detect by:

```
near_miss = (outcome != success) AND (max_progress_metric / success_threshold) > 0.85
```

Near-misses get **priority** in SFT pairing (a near-miss paired with a similar success gives a clean DPO pair) and in consolidator attention.

### 30.3 DPO pairing strategy

For DPO fine-tuning of the fast LLM:

- **Pair** `(s, a_success, a_failure)` where both came from similar observations within the same skill.
- Similarity metric: cosine on `(qpos, ee_pose, semantic_summary_embedding)`; threshold 0.85.
- **Discount factor**: action distance ≤ 0.3 in the chosen norm to avoid pairing wildly different decisions.
- We aim for 1 success per 5 failures — that's our pairing budget. We don't try to extract DPO pairs from the first batch where success rate is < 5%.

### 30.4 Episode-cheap mode

The first N trials (default N=200, per skill) run in **episode-cheap mode**:

- No rosbag recording.
- Image stream downsampled to 320×240, 3 Hz (instead of 480×640, 10 Hz).
- Sidecar logs full; HDF5 still written but minimal.
- LLM rationale text not logged on every tick (sample 1 in 5).

Trade: lose ~80% of disk volume; lose ~40% of fidelity for retrospective analysis. But we get to iterate fast and avoid filling the Jetson SSD before the first useful skill emerges.

Promotion: a trial is **upgraded** to "rich-mode" replay if it's a success or a near-miss. We keep a tail buffer in RAM (last 30 s of full-fidelity obs) and dump it on outcome=success/near-miss so we have the full record retroactively. This is essential — you can't decide a trial was interesting until it's over.

### 30.5 Exploration policy

Each ExperimentPlan declares a `mix`:

```yaml
mix:
  baseline:    0.6        # plan-only, low-temp fast LLM
  guided:      0.2        # plan + peer narration
  exploratory: 0.2        # higher-temp fast LLM, watcher silent unless abort
```

Exploratory trials produce diversity but worse success rates; they're tagged so SFT can downweight or exclude.

### 30.6 Recovery skills are mandatory

Without a `_primitives/reset_safe_home.py`, every failure becomes a human-reset event. We require:

- **`reset_safe_home`** — universal arm-home, base-park. Runs first; if it fails, human is paged.
- **Per-skill `reset.py`** — scene reset (object back into start pose) where the bot can do it.
- **Human-reset events** are tracked in `state/experiments.sqlite`; experiments that hit > N=10 human resets per 50 trials are auto-paused.

---

