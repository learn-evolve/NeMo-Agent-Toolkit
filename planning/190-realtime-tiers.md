# 27. Real-time tiers — the 10 ms correction reality

The user asked for live <10 ms corrections. **No LLM achieves this.** Smallest practical local LLM (TinyLlama 1.1B at INT4 on Orin) is ~50 ms first-token, ~30 ms/token after — a 30-token action JSON is 100–900 ms. Ollama 3B Qwen is 100–250 ms steady state. Claude over network is seconds.

So 10 ms corrections must come from a layer **below** the LLM. The system is three concentric control loops, each with a different time budget:

| Tier      | Budget     | Owner                         | What it does                                               |
| --------- | ---------- | ----------------------------- | ---------------------------------------------------------- |
| Reflexive | **≤ 10 ms** | pure Python (no LLM)          | safety envelope, joint/velocity clamps, cord guard, action interpolation between chunks, watchdog timeouts |
| Tactical  | 50–200 ms  | fast LLM (Ollama)             | residual action / chunk emission, plan amendments (small) |
| Strategic | seconds-to-minutes | Claude (and Codex for code)   | plan generation, consolidation, skill rewrites, PRs       |

### 27.1 The reflexive layer (no LLM, hot loop)

A single Python process — `harness_control.reflexive.Loop` — runs in its own thread/process at the bridge's tick rate (we target 100 Hz; 10 ms cycle). It owns:

- **Latest applied plan version.** A snapshot, not the source of truth.
- **Latest emitted action chunk** from the Tactical layer (≤ 500 ms horizon).
- **Cubic / linear interpolator** that produces a per-tick command from the active chunk.
- **Safety envelope** (`safety_envelope.check`) — already <100 µs typical (capsule SDFs are cheap).
- **Watchdogs**: tactical-LLM late, sensor stale (no obs in 50 ms), bridge dropped.

Logic each 10 ms tick:

```
1. obs = bus.latest("obs.proprio")           # non-blocking, last-value cache
2. if obs is None or obs.age_ms > 50: emit hold_pose() ; continue
3. world  = state.fresh_world()
4. tgt    = chunk_interpolator.sample(now)   # the next interpolated target
5. verdict = safety_envelope.check(obs.qpos, obs.qvel, world, tgt)
6. if verdict == abort:    tgt = retreat_pose() ; record(abort_reason)
   elif verdict == warn:   tgt = scale(tgt, 0.5)
7. bridge.send(tgt)
8. record(tick_log)
```

This is the loop that delivers <10 ms response. It never calls an LLM, never reads from MQTT, never blocks on disk.

### 27.2 The tactical layer (fast LLM, the residual)

The fast LLM produces **action chunks**, not single actions. Default chunk: 5 targets covering 500 ms at 100 Hz interpolation (10 ticks per LLM-emitted target). The reflexive layer fills the gaps. If a new chunk arrives, the reflexive layer cross-fades over 30 ms.

This buys us:
- **LLM at 100 ms** still gives smooth control at 100 Hz, because chunks overlap.
- **A late LLM** does no harm: the previous chunk continues until its horizon expires; then the reflexive layer holds the last target with reduced velocity authority.

Chunk schema (replaces simple Action when emitted):

```jsonc
{
  "kind": "joint_chunk" | "cartesian_chunk" | "twist_chunk",
  "issued_at_seq": 247,
  "horizon_ms": 500,
  "targets": [ { "t_offset_ms": 100, "vec": [...] }, ... ],   // 5 entries default
  "interp": "linear" | "cubic",
  "preempt_on": ["narration.abort","safety.warn","obs.semantic.change>0.3"],
  "expires_at_seq": 297,
  "source": "fast_llm",
  "rationale": "blend peer correction j5:-0.21 into plan.next"
}
```

`preempt_on` is a small DSL the reflexive layer evaluates; chunks die instantly on a matching event without an LLM round-trip.

### 27.3 LLM-budget timing rules

Strict execution policy in the executor:

| LLM call result            | Reflexive layer behavior                                        |
| -------------------------- | --------------------------------------------------------------- |
| returned in ≤ 60 ms soft   | apply new chunk normally                                        |
| returned in 60–100 ms      | apply new chunk, log `lln_soft_late`                            |
| returned in 100–200 ms hard| apply new chunk but downweight rationale in SFT                 |
| not returned in 200 ms     | cancel the LLM call, keep previous chunk, log `llm_hard_late`   |
| invalid JSON               | reject, keep previous chunk, log `llm_invalid`                  |
| safety-envelope rejection  | reject, log `llm_unsafe`, downweight in SFT                     |

The executor only ever has **one outstanding LLM call**. New ticks fold into the existing call (latest-obs wins); we don't queue.

### 27.4 Graceful degradation modes

The bot stays useful even when components disappear:

| Failure                       | Degradation                                                                |
| ----------------------------- | -------------------------------------------------------------------------- |
| Local LLM dies / OOM          | Reflexive holds last chunk to horizon, then to safe pose. Trial marked `failure_executor_down`. |
| Peer bot dropped (MQTT down)  | No narration consumed; trial proceeds solo. Watcher role suspended.        |
| Claude unreachable            | Trial Runner continues running the existing plan; no new plans queued; alarms after 5 min. |
| Bridge stalls (no obs > 100 ms)| Reflexive emits zero-velocity command + holds; safety envelope handles arm. |
| Codex IPC backlog > 50 msgs   | Pause new patch proposals; alarm; preserve order.                          |

Every degradation emits an `evt.degrade` log and a TTS announcement ("connection to peer lost") so the human hears the room change shape.

---

