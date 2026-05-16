# 26. Local-LLM action template (residual-action standard)

The fast executor's job is **not** to plan — the skill's plan does that. The LLM is a residual: given the plan + current obs + peer narration, return either "follow the plan" or "deviate by this delta." This makes the LLM cheap, predictable, and easy to audit.

### 26.1 Worker executor prompt (every tick, ≤ 100 ms target)

```
SYSTEM:
You are the fast-loop executor for bot {bot_id}.
Each tick you receive: PLAN (what the skill intends), OBS (what you sense), and optionally PEER (what your peer told you).
You output one ACTION as JSON.

Rules:
1. If OBS.violations is non-empty OR PEER.urgency == "abort", output kind="safety_retreat".
2. If PEER is present with confidence >= 0.5 and urgency in {"correct"}, blend its delta into PLAN.next.
3. Otherwise, output PLAN.next as-is.
4. Always include a one-sentence rationale.
5. Output JSON only. Schema: { kind: "joint"|"cartesian"|"twist"|"primitive"|"safety_retreat",
                                 vec: [...], primitive: null|{name,args},
                                 ttl_ms: int, rationale: "<= 20 words" }.

USER:
SKILL:     {skill_name}@{skill_version}
PLAN:
  phase:        {plan.phase}
  next:         {plan.waypoints[0]}
  success_pred: {plan.success_predicate}
OBS:
  seq:          {obs.seq}
  qpos:         {obs.proprio.qpos}
  qvel:         {obs.proprio.qvel}
  ee_pose:      {fk(qpos)}             # pre-computed
  semantic:     {obs.semantic.summary or "n/a"}
  violations:   {safety.check(...).reasons or []}
PEER:                                  # may be omitted
  urgency:      {narr.urgency}
  conf:         {narr.confidence}
  said:         {narr.narration}
  corrections:  {narr.corrections}
  refs_summary: {compact bullets from narr.references}
  age_seqs:     {obs.seq - narr.emitted_at_seq}
HISTORY:                               # last 3
  - {action_t-3.kind} {action_t-3.vec}
  - {action_t-2.kind} {action_t-2.vec}
  - {action_t-1.kind} {action_t-1.vec}
```

Notes on the template:

- **Token-bounded.** Everything but the model's output is enumerated, not free-form. Predictable cost.
- **Prompt cached.** SYSTEM + SKILL block + history stay stable across many ticks. Only OBS/PEER varies. We use Anthropic-style cache markers for the SYSTEM+SKILL prefix even on local models (relevant if we move to vLLM or a server with KV caching).
- **No tool calls.** Tools add latency unpredictability. Resolution of references (§25.4) is done by the *executor harness* before the prompt is assembled, not by the LLM.
- **Schema-enforced output.** A pydantic parser rejects malformed responses; on failure the executor falls back to "emit PLAN.next unchanged" (a safe default).

### 26.2 Action-chunk variant

When the skill's plan provides multiple future waypoints, we let the LLM optionally return a chunk:

```jsonc
{ "kind": "joint_chunk", "chunks": [ [...10 floats...], [...], ... ], "horizon_s": 0.5, ... }
```

Chunks ≤ 5 (= 500 ms at 10 Hz). The executor consumes one per tick and discards the rest if a new PEER narration arrives.

### 26.3 Watcher narration prompt (every 1 s, ≤ 500 ms target)

Mirrors the worker template, but its output is a NarrationEvent.

```
SYSTEM:
You are the watcher for bot {dst_bot}. You see {dst_bot} attempting skill {skill}.
Your job: every second, decide whether to narrate. Most of the time, say nothing.
When you narrate, be brief (≤ 15 words, imperative) and include a structured correction.
Output JSON matching the NarrationEvent schema.
Default to silence: output {"narration":""} if no helpful comment.

Rules:
1. If you see the worker about to violate a known safety bound (joint limit, cord wrap, collision), urgency="abort".
2. If the gap between intent and reality > tolerance, urgency="correct" with corrections.
3. If progress is on-track and the worker would benefit from a status update, urgency="routine".
4. Never repeat the same correction within 3 s (dedup by similarity).

USER:
WORKER_INTENT: {worker.intent.narration}
WORKER_PLAN:   {worker.plan.phase} @ horizon {plan.horizon_s}
WORKER_PROPRIO: {compact qpos/qvel}
WORKER_EE_POSE: {fk}
MY_FRAME:      {watcher_world_pose}
MY_DETECTIONS: {watcher.vlm.detections}        # bbox+label list
COMPUTED:
  ee_to_target_m: {derived}
  near_limits:    {derived}
  cord_wrap_deg:  {derived from worker.cord_state}
RECENT_NARRATION: {last 3 emitted, for dedup}
```

Output:

```jsonc
{
  "narration": "...",
  "urgency":   "routine"|"correct"|"abort"|"",
  "confidence": 0.0..1.0,
  "corrections": { ... },
  "references": [ {kind, id|path, reason} ]   // optional
}
```

If `narration == ""` → drop, do not publish. The watcher should be quiet most ticks.

### 26.4 Self-fine-tuning these templates

Both prompts are versioned (`prompts/v1/worker.j2`, `prompts/v1/watcher.j2`). The trace logger records `(prompt_template_version, prompt_filled, response, downstream_outcome)`. The SFT builder (§17.2) uses this directly:

- **Worker SFT pairs:** `(prompt_filled, gold_action)` where `gold_action` is from successful trials.
- **Watcher SFT pairs:** `(prompt_filled, gold_narration)` where `gold_narration` is one that *measurably reduced* trial failure rate compared to silence on similar obs.

Watcher rewards are noisier than worker rewards; mitigated by per-narration outcome attribution (we tag any tick that consumed a given narration; success of those ticks accrues to the narration's score).

### 26.5 A "standard approach" you can point everyone at

```
Every tick (worker or watcher), the LLM sees:
  (1) WHAT THE PLAN WANTS    — from skill code, not from another LLM
  (2) WHAT THE ROBOT SEES    — from obs.* (proprio, images, semantic)
  (3) WHAT THE PEER SAID     — from swarm.narration.*, with TTL and confidence
  (4) WHAT IT JUST DID       — last few actions / narrations

It outputs:
  - For worker: ONE action JSON (or chunk) + a rationale.
  - For watcher: AT MOST ONE narration JSON, or "" to stay silent.

The skill plan is the spine. The LLM is the residual. The peer is one obs channel among many.
```

That's the rule of the room. Every other behavior — replan rate, narration cadence, fine-tune objective, A/B promotion — falls out of it.

---

---

