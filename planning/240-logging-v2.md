# 32. Logging templates v2 (event types + retention)

A tightening of §8.7 now that we have plan amendments, chunks, narration, IPC, and three model tiers.

### 32.1 Event-name conventions

Dotted; `<domain>.<noun>.<verb>` or `<domain>.<noun>`. Examples:

```
trial.start         trial.stop          trial.success
plan.amend.proposed plan.amend.applied  plan.amend.rejected
chunk.issued        chunk.consumed      chunk.preempted
action.emitted      action.clipped      action.aborted
safety.warn         safety.abort
cord.warn           cord.abort          cord.reset
narration.text      narration.numeric
peer.role           peer.calibrated
ipc.message
llm.call            llm.late            llm.invalid
sft.pair            sft.adapter.swap
voice.say           voice.heard
user.directive
degrade.start       degrade.end
```

Grep-able. New event names go in `harness_control/channels.py` as constants; agents never invent strings.

### 32.2 Action-tick log line (full schema)

```jsonc
{
  "ts":       "...",
  "comp":     "reflexive",
  "event":    "action.emitted",
  "trial_id": "...",
  "seq":      247,
  "plan_id":  "01JC...",
  "plan_ver": 7,
  "chunk_id": "01JD...",
  "target":   {"kind":"joint", "vec":[...]},
  "safety":   {"verdict":"ok"},
  "obs_age_ms": 8,
  "ll m_in_flight": false,
  "data": {}
}
```

A trial accumulates ~100 of these per second. At 60 s trial, that's 6000 lines, ~1 MB jsonl. Compressible to ~100 KB gzipped.

### 32.3 LLM trace line (prompt + response)

In rich mode: every tick. In cheap mode: 1 in 5 sampled, always sampled at narration-receipt and plan-amendment events.

```jsonc
{
  "ts":        "...",
  "comp":      "executor",
  "event":     "llm.call",
  "trial_id":  "...",
  "seq":       247,
  "model":     "qwen2.5:3b-orch-v3",
  "prompt_template": "worker.v1",
  "prompt_hash":     "sha256:…",
  "prompt_size":     1843,            // tokens
  "response_size":    47,
  "latency_ms":       142,
  "response_valid":   true,
  "response":  {/* the parsed Action/Chunk + rationale */},
  "filled_in": "runs/.../llm_traces/0247.txt"   // optional full text
}
```

### 32.4 Tiered retention

| Tier        | Local retention                                    | Pushed to                              |
| ----------- | -------------------------------------------------- | -------------------------------------- |
| trial.json  | forever (committed to repo for successful trials)  | git history                            |
| plan_history.jsonl | 30 days local                                | HF dataset with episode                |
| actions.jsonl | 30 days local                                    | HF dataset (compressed)                |
| chunks.jsonl | 30 days local                                     | HF dataset (compressed)                |
| narration.jsonl | 30 days local                                  | HF dataset                             |
| annotations.jsonl | forever (small)                              | HF dataset                             |
| log.jsonl   | 14 days local rotating                             | --                                     |
| llm_traces.jsonl | 14 days local rotating (rich) / 30 days (cheap) | HF (sampled)                      |
| episode.h5  | forever for keepers; reaper deletes losers > 14 days | HF dataset                          |
| bag.mcap    | 7 days local                                       | B2 / S3 / HF LFS                       |
| videos/*.mp4 | 7 days local                                      | HF media (sampled)                     |

A daily `harness log gc` enforces retention. Configurable in `state/retention.yaml`.

### 32.5 Logging templates and code

Every component imports a logger factory:

```python
from harness_control.logging import get_logger
log = get_logger("trial_runner")          # binds comp="trial_runner"
log.event("trial.start", trial_id=..., data={...})
```

The factory writes through `evt.log` Redis publish AND a direct jsonl handle. Output is always one schema-validated line. Validation is on by default (lazy via msgspec).

### 32.6 The "fixed slots" rule

Every LogEntry has exactly the fields in §8.7 + the §32.2 schema. Anything component-specific goes in `data`. **No new top-level fields** introduced by individual agents. Stops field-explosion when 10 agents are writing logs.

---

