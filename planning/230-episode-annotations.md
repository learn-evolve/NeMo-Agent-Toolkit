# 31. Episode annotations & session state

The canonical episode `.h5` is **immutable once written**. The fast LLM still wants to mark notable moments and tag actions. Solution: sidecar files written in parallel.

### 31.1 Sidecar files

For each trial `runs/<exp>/trials/<n>/`:

| File                | Writer                      | Content                                                            |
| ------------------- | --------------------------- | ------------------------------------------------------------------ |
| `trial.json`        | trial_runner                | TrialSpec + TrialResult                                            |
| `plan_history.jsonl`| plan_manager                | every PlanVersion, applied or rejected                             |
| `actions.jsonl`     | reflexive_loop              | every executed action target with timestamp + safety verdict       |
| `chunks.jsonl`      | executor (tactical)         | every emitted chunk from fast LLM + preempt outcome                |
| `narration.jsonl`   | watcher_agent (if peer)     | every NarrationEvent emitted at this trial                         |
| `annotations.jsonl` | fast LLM (worker)           | "interesting moment" tags, free-form (§31.2)                       |
| `log.jsonl`         | logging tee                 | all LogEntry events                                                |
| `llm_traces.jsonl`  | executor                    | prompt template version + filled prompt + response (sampled in cheap mode) |
| `episode.h5`        | episode_writer              | the canonical innate-os format file                                |
| `bag.mcap`          | bridge (rich-mode only)     | full ROS bag                                                       |
| `videos/cam_N.mp4`  | bridge (rich-mode only)     | H.264 from JPEG stream                                             |

### 31.2 Annotations from the fast LLM

The fast LLM can opt to emit an annotation in its tick response:

```jsonc
{ "kind": "joint_chunk", "..": "..",
  "annotate": {
    "tag": "near_miss",
    "note": "gripper closed 8mm low; object slipped on contact",
    "links": [{"kind":"obs","seq":247}]
  }
}
```

These accumulate in `annotations.jsonl`. Consolidator (Claude) reads them. They become **labels for the SFT pair builder** ("this action was self-annotated as a near-miss").

### 31.3 What the fast LLM can interact with mid-trial

Permitted writes from Ollama tick:
- `ctl.plan.amend` — propose plan amendment (subject to PlanManager).
- `evt.annotate` — write to `annotations.jsonl`.
- `act.cmd` / `act.chunk` — emit action target.

Forbidden writes from Ollama tick:
- Any file under `~/.learning-harness/control/` or `lib/`.
- `episode.h5` (read-only mid-trial; written once at close).
- `state/experiments.sqlite` (only the trial_runner writes).
- IPC inboxes for Claude/Codex (the fast LLM doesn't talk to them).

### 31.4 Session state

A `session.json` lives at `runs/<exp>/session.json` and tracks:

```jsonc
{
  "exp_id": "...",
  "started_at": "...",
  "active_trial": "0042" | null,
  "current_plan_id": "01JC...",
  "current_plan_version": 7,
  "trial_active_lock": true,
  "mode": "rich" | "cheap" | "exploratory",
  "models": {
    "fast_llm":   "qwen2.5:3b-orch-v3",
    "claude":     "claude-opus-4-7",
    "watcher_llm":"qwen2.5:3b-watch-v2"
  },
  "peer":   { "id": "maurice-02", "online": true, "role": "watcher" }
}
```

The reflexive loop reads `current_plan_id` at the start of each tick. PlanManager updates it atomically.

---

