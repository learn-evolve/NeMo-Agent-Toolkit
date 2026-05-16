# 25. Peer narration protocol

How the watcher talks to the worker — and how it lands in the worker's next decision. Designed so the *human listening in* gets the same signal as the worker LLM.

### 25.1 Three streams, one event

Every narration emits **simultaneously** on three streams:

```
                           ┌── swarm.narration.text     → TTS plays out loud
watcher emits NarrationEvent ─── swarm.narration.numeric  → JSON to worker's obs.semantic
                           └── swarm.narration.intent    → log/record only (optional self-narration)
```

The TTS path makes it "out loud" so the human + the watcher's own mic confirm the message. The numeric path is what the worker's executor actually conditions on. Both carry the same `id` so we can reconcile and log latency.

### 25.2 NarrationEvent schema

```jsonc
{
  "id":              "01JC...",                  // ULID — links text/numeric streams
  "src":             "maurice-02",
  "dst":             "maurice-01" | "*",
  "ts":              1715890245.123,
  "valid_until_seq": 250,                        // worker frame at which this expires
  "urgency":         "routine" | "correct" | "abort",
  "confidence":      0.82,                       // [0,1] watcher's self-estimate
  "narration":       "rotate wrist negative 12 degrees",  // ≤ 15 words, imperative
  "corrections": {
    "ee_translation_m":  [0.05, 0.0, -0.03],
    "ee_rotation_rpy":   [0.0, 0.0, -0.21],
    "joint_deltas_rad":  {"j5": -0.21},
    "warnings":          ["near_joint_limit:j2", "cord_wrap_540deg"],
    "abort":             false
  },
  "references": [                                // "check your logs"
    {"kind": "trial",   "id":  "exp-…/0023", "reason": "same wrist drift, see corrections"},
    {"kind": "episode", "path": "skills/pick_socks/episodes/exp-…/0024.h5"},
    {"kind": "doc",     "path": "innate-docs/software/skills/manipulation.md#wrist-drift"}
  ],
  "trace": {
    "watcher_obs_seq": 12047,
    "vlm_model":       "innate_vlm@v3",
    "frame_path":      "/tmp/harness-shm/exp-…/watch_0042/cam_2/0247.jpg"
  }
}
```

### 25.3 Urgency tiers — semantics

| Urgency  | Worker behavior                                                          | TTS pacing | Worker LLM cost                                                   |
| -------- | ------------------------------------------------------------------------ | ---------- | ----------------------------------------------------------------- |
| `routine` | Folded into next prompt as context; LLM may or may not act on it.        | Normal     | No extra call; lives in the next-tick template.                   |
| `correct` | Force-route through fast LLM at this tick; bias the action by the delta. | Slightly louder | One extra fast-LLM call this tick if not already scheduled.       |
| `abort`  | Immediately emit `safety_retreat`; ignore the plan; drain the queue.     | Interrupt-priority TTS | No LLM call — handled by safety envelope directly.                |

`abort` bypasses the LLM entirely. The other tiers are *suggestions* the LLM is free to weigh.

### 25.4 The "check your logs" pattern

Narration can reference past artifacts. The references resolve like this:

- **`kind: "trial"`** — worker looks up the trial in `state/experiments.sqlite`, retrieves its `summary` row and the consolidator's notes. One sentence summary is pre-extracted; full episode is fetched on demand.
- **`kind: "episode"`** — path is to a local .h5 (or HF dataset URI). Worker may pull a single observation frame from it for visual reference; not a full replay.
- **`kind: "doc"`** — markdown path inside `innate-docs` (or `innate-os`). Worker pulls the relevant heading section.

These are *resolved by the executor's pre-prompt step* (not by the LLM tool-calling) so latency is predictable. Max 3 references included per tick; older ones drop first.

### 25.5 Self-narration ("I'm about to do X")

The worker narrates its own intent on `swarm.narration.intent`. This is **not** TTS — it's logged and visible to the watcher's narration model so the watcher knows what the worker thinks it's doing. Format:

```jsonc
{ "src": "maurice-01", "intent": "approach sock from above and grasp center seam", "horizon_s": 2.0, "plan_id": "..." }
```

Watcher's narration template (§26.3) takes this as input: "the worker thinks it's doing X; I see Y; emit a correction."

### 25.6 Turn handover signals

Embedded in narration when applicable:

```jsonc
{ "urgency": "routine", "narration": "I see the object clearly now — your turn",
  "turn_request": { "give_to": "self", "after_trial": true } }
```

Turn-management is handled by `role_agent.py` consuming these. Never abrupt mid-trial.

### 25.7 What the human hears

The human in the room hears the watcher's TTS at conversational volume. The worker's own actions are *also* audible because the worker self-narrates on big events ("starting trial", "I am retreating") — at lower volume to keep the watcher's narration dominant. We deliberately do not narrate at every tick; budget is **≤ 1 utterance every 2 seconds** per bot, ranked by urgency.

---

