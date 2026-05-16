# 35. Interrupts — the authority model

This is the most safety-critical part of the system. Five rules first, then mechanics.

> 1. **Every interrupt has a numeric authority level**. Higher levels preempt lower ones. Same-level interrupts are FIFO.
> 2. **Every interrupt names a deceleration profile and an exit mode**. Mode says where we end up; profile says how we slow down getting there.
> 3. **Atomic segments delay non-emergency interrupts to their boundary**. Level 0–2 still preempt instantly. Above 2, queue.
> 4. **Recovery never recovers itself**. If recovery violates safety, we escalate to Mode H (hold) and page a human. We do not retry recovery automatically.
> 5. **Resume requires an explicit, audited directive**. The robot will not silently un-pause.

### 35.1 Authority ladder

| Level | Source                          | Examples                                                     | Exit mode | Deceleration         |
| ----- | ------------------------------- | ------------------------------------------------------------ | --------- | -------------------- |
| **0** | Hardware                        | E-stop button, watchdog timer expires, brownout              | **H**     | Max-torque brake     |
| **1** | Safety envelope                 | self-collision predicted, joint hard limit, ground collision | **H/R**   | 50 ms smooth-stop    |
| **2** | Peer abort                      | watcher: "STOP, you'll hit me"; cord overwrap                | **H**     | 50 ms smooth-stop    |
| **3** | User abort                      | "Maurice, stop"; keyboard ctrl-c                             | **H**     | 200 ms decel         |
| **4** | System fault                    | obs stale > 100 ms; encoder NaN; LLM hard-late; bridge down  | **R**     | retreat-to-safe      |
| **5** | Task failure                    | timeout, no-progress, object lost                            | **R/S**   | retreat or settle    |
| **6** | Task success                    | success predicate fired                                      | **S**     | finish current chunk |
| **7** | User directive (non-stop)       | pause, skip, edit_plan                                       | **S/A**   | settle then apply    |
| **8** | Peer turn request               | "your turn"                                                  | **A**     | wait for trial end   |
| **9** | Plan amendment (fast LLM)       | "blend peer correction"                                      | **A**     | no decel; PlanManager|

Levels 0–3 are **emergencies**. Levels 4–5 are **faults / task failures**. Levels 6–9 are **graceful transitions**.

### 35.2 Exit modes

Each interrupt declares one. The reflexive loop dispatches.

- **Mode H — Halt.** Decelerate to zero velocity, hold pose (active torque against gravity; **never zero-torque**, the arm will fall). Disarm tactical layer. Wait for explicit `resume` directive. Used for level 0–3 and for unrecoverable level 4 faults.
- **Mode R — Retreat.** Execute a planned move toward a known safe pose (joint-space "home" by default; per-skill override). Throughout retreat: only safety envelope runs; tactical LLM cancelled; logging continues. Land in IDLE. Used for level 1 envelope (when retreat is safe), level 4 faults, level 5 task failures where the world isn't broken.
- **Mode S — Settle.** Finish the current chunk to its horizon (≤ 500 ms remaining), hold pose, finalize logs, emit summary. Used for level 5 success, level 6 success, level 7 pauses.
- **Mode A — Amend.** No motion change; the plan or the role swaps cleanly. Applied at a chunk boundary or trial boundary. Used for level 7 directives, level 8 turn requests, level 9 fast-LLM amendments.

The dispatcher is a 30-line state machine, not an LLM. It's the single most-tested piece in the harness.

### 35.3 Deceleration profiles

Per profile, the reflexive loop overrides the active chunk's target with a deceleration trajectory:

```python
def decel_target(profile, q_now, qd_now, t_ms_since_trigger):
    if profile == "brake_max":          # level 0
        return clamp_to_zero_vel(q_now, qd_now, max_decel=J_MAX_DECEL)
    if profile == "smooth_50ms":        # level 1–2
        return cubic_ease_to_zero(q_now, qd_now, duration_ms=50, t=t_ms_since_trigger)
    if profile == "decel_200ms":        # level 3
        return cubic_ease_to_zero(q_now, qd_now, duration_ms=200, t=t_ms_since_trigger)
    if profile == "retreat":            # level 4–5
        return retreat_trajectory.sample(t_ms_since_trigger)   # pre-planned at trial start
```

Per-joint max deceleration constants in `state/anatomy_<bot>.pkl`. The same envelope check runs on the decel target — if even *stopping* would violate something, we fall back to brake_max for the offending joint and accept the jerk. **Stopping safely is more important than stopping smoothly.**

### 35.4 Atomic segments

Some action sequences must complete or fail definitively (grasp-close, pour, handshake). The skill declares them in its plan:

```jsonc
{
  "atomic_segments": [
    { "from_seq": 240, "to_seq": 260, "id":"grasp_close",
      "on_interrupt": "complete" | "abort_with_recovery",
      "recovery": "open_gripper_lift_5cm" }
  ]
}
```

Rules during an atomic segment:

- **Levels 0–2** preempt instantly. Atomic claims do not override hardware safety or peer-detected collisions.
- **Levels 3–9** queue at the segment boundary. The level is preserved; FIFO within level.
- The skill's declared `recovery` runs after `abort_with_recovery` segments. It does not run after `complete` segments.

This prevents the bot from dropping an object mid-grasp because a low-priority interrupt fired, while still letting the safety envelope cut the segment if continuing would harm.

### 35.5 Voice is the redundant abort channel

If MQTT drops, the watcher cannot reach the worker over the network. But it can still **shout**. The worker's mic pipeline is a privileged path:

```
voice_agent.heard("STOP MAURICE")   →  feedback_daemon classifies →
   evt.user_directive{kind:"user_abort", level:3, src:"voice"}
```

Wake-word matching uses the bot's display name plus a small whitelist (`STOP`, `HALT`, `ABORT`, `EMERGENCY`). False positives are *acceptable* in this direction — a spurious stop is recoverable; a missed stop is not.

This means the audible TTS narration we already need carries a second hat: it's the redundant safety channel.

### 35.6 Cross-bot interrupts (watcher → worker)

Three concurrent paths, in increasing reliability:

1. **MQTT** (low-latency, lossy): `swarm.narration.numeric{urgency:"abort"}` lands as level-2.
2. **Voice** (mid-latency, robust): "STOP MAURICE" shouted by the watcher.
3. **Light/IR beacon** (out of scope for now): a future high-priority physical signal.

All three carry the same `interrupt_id` ULID so we don't double-handle. The dispatcher de-dupes on `id` and on `cause hash within 100 ms`.

### 35.7 Idempotent handling

```python
def fire(interrupt):
    if seen(interrupt.id): return                          # exact ID dedup
    if cause_seen_within(interrupt.cause_hash, 100):       # cause coalescing
        upgrade_level_if_higher(interrupt)
        return
    record(interrupt)
    dispatcher.handle(interrupt)
```

Multiple instances of "the same thing" don't compound. Higher-level re-fires upgrade priority of the already-handled cause.

### 35.8 Resume policy

After Mode H, the bot is IDLE. Resume requires **all** of:

- An explicit directive: voice "Maurice resume", IPC message, or harness CLI.
- Fresh obs (age < 50 ms).
- Safety envelope passes for current pose and for the next planned chunk.
- Peer reachable (or peer-required mode disabled).
- Interrupt budget for the trial not exhausted.

If any fails, the directive is logged as `resume_refused{reasons}` and the bot stays idle. The watcher's TTS announces why.

Resume options:
- `continue` — only valid for level 7 pauses; re-arms tactical layer at the same plan version.
- `retry` — restart the current trial from the beginning, same plan.
- `abort_trial` — mark the trial failed with the original interrupt cause; advance to next trial.

### 35.9 Interrupt budget per trial

A trial that's hitting many interrupts is signalling a structural problem. Hard caps:

| Level cause                 | Cap per trial | On exceed                            |
| --------------------------- | ------------- | ------------------------------------ |
| Level 1–2 (envelope, peer)  | 3             | Auto-fail trial, mark `failure_unstable` |
| Level 4 (system fault)      | 2             | Pause batch, page operator           |
| Level 5 (task failure)      | (terminal)    | Trial ends                           |
| Level 9 (LLM amendments)    | 6             | Throttle LLM; log `amendment_overrun`|

Caps are configurable. The point is: if the plan is structurally bad, we'd rather declare it bad than thrash.

### 35.10 Interrupt log events (canonical schema)

```jsonc
{ "event": "interrupt.fired",
  "id":     "01JC...",
  "level":  1,
  "source": "safety_envelope",
  "cause":  "self_collision_capsule_j5_torso",
  "cause_hash": "sha1:…",
  "state": { "trial_id":"...", "seq":247, "plan_id":"...","plan_ver":7,
             "atomic_segment_id":null, "phase":"approach" },
  "exit_mode": "R",
  "decel_profile": "smooth_50ms",
  "recovery": { "kind":"retreat", "target":"last_safe_pose", "est_ms":1200 }
}

{ "event": "interrupt.progressed",
  "id":     "01JC...",
  "phase":  "decel_done" | "retreating" | "at_safe"
}

{ "event": "interrupt.resolved",
  "id":     "01JC...",
  "duration_ms": 1100,
  "successor_state": "IDLE",
  "trial_outcome_impact": "failure_safety"
}
```

All three carry the same `id`. Linked in `runs/<exp>/trials/<n>/interrupts.jsonl`.

### 35.11 Where the interrupt module lives

In the Spine. `harness_control/interrupts.py` defines:

- `Interrupt` dataclass with `level`, `source`, `cause`, `cause_hash`, `id`, optional `decel_profile`, optional `exit_mode`.
- `InterruptLevel` enum (0–9 + named aliases).
- `Dispatcher` — the state machine.
- `register_source(name, callable)` — every subsystem (safety envelope, peer bridge, voice, LLM watchdog) calls this at startup.
- `dispatcher.subscribe(level_min, callback)` — the trial runner and the watcher agent subscribe.

The Spine ships an `Interrupt` schema, the Dispatcher ABC, and a default in-process Dispatcher. Agent 9 implements the priority queue + decel profiles; Agent 1 wires the cross-process Redis path for cross-bot interrupts.

### 35.12 Open question (deferred decision)

How long should the bot wait at Mode H before paging? Default 60 s. If user / Claude / watcher hasn't acted by then, escalate (PushNotification, SMS via openclaw, whatever). Confirm threshold.

---

