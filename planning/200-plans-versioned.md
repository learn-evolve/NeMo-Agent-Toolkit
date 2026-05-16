# 28. Plans as first-class versioned artifacts

Plans are mutable across a trial — by the skill itself, by the fast LLM, by Claude (between trials). To re-evaluate after the fact we need to know who changed what, when, and what outcome followed.

### 28.1 PlanVersion

```jsonc
{
  "plan_id":       "01JC...",                  // ULID stable across a single plan lineage
  "version":       7,                          // monotonic per plan_id
  "parent_version":6,
  "trial_id":      "exp-…/0042",
  "issued_at_seq": 247,
  "issued_by":     "skill" | "fast_llm" | "claude" | "user_directive",
  "reason":        "peer narration: rotate j5 -12°",
  "diff": {
    "phase":      { "from": "approach", "to": "approach" },
    "waypoints":  { "replace_index": 0, "new": [...] },
    "horizon_s":  { "from": 3.0, "to": 1.5 },
    "success_predicate": null                   // unchanged
  },
  "applied":       true,
  "rejected_reason": null
}
```

### 28.2 Plan amendment flow

```
Fast LLM proposes:   ctl.plan.amend  {plan_id, parent_version, diff, source:"fast_llm", rationale}
                       │
                       ▼
PlanManager validates (a thin pure-Python service):
  1. parent_version matches current?               (no  → reject "stale")
  2. diff is structurally valid?                   (no  → reject "schema")
  3. resulting plan passes safety_envelope.check?  (no  → reject "unsafe")
  4. amendment frequency under budget?             (no  → reject "rate_limit")
                       │
                       ▼
On accept:   plan.current ← new PlanVersion ; publish plan.applied
On reject:   publish plan.rejected{reason} ; record for SFT
```

Budget: max 1 amendment per 500 ms by fast_llm, max 1 per second by user_directive, unlimited by skill. Tunable.

### 28.3 Plan history

Each trial accumulates an ordered list of PlanVersions, written to `runs/<exp>/trials/<n>/plan_history.jsonl`. Re-evaluation (§28.4) reads this directly.

### 28.4 Post-trial re-evaluation (Claude)

Claude consolidator gets, per trial:

1. The PlanVersion lineage (who proposed what, when, applied/rejected).
2. Per-window outcome attribution: for each PlanVersion, the subset of action ticks that ran under it, and what happened (progress metric delta, safety events, peer narration, eventual outcome).
3. The watcher's narration stream tied to those windows.

Re-eval prompt (Claude):

```
You receive a TrialDossier (schema below).
For each PlanVersion: did it help, hurt, or no-op? What evidence?
For the trial as a whole: what is the most-likely cause of the outcome?
Propose ≤ 3 follow-up changes (skill code, plan template, narration policy, fast-LLM prompt) ranked by expected impact.
Output: TrialReEval JSON.
```

This produces feedback Claude can route to:
- **Codex** (via Maildir): "apply this skill code change."
- **Self** (next planner pass): "next exp should test variant X."
- **Watcher narration template**: "in this situation say Y, not Z."

Result: every trial — pass or fail — feeds back into one of the three model tiers. Failures are not wasted.

### 28.5 Plan ownership rules

| Who           | Can amend                              | Cannot amend                                |
| ------------- | -------------------------------------- | ------------------------------------------- |
| Skill code    | anything in the plan it owns           | nothing — it's the author                   |
| Fast LLM      | `waypoints`, `horizon_s`               | `success_predicate`, `phase` transitions    |
| Claude        | anything (between trials only)         | nothing during a live trial                 |
| User directive| `phase` (via "skip to retract" etc.), `success_predicate` | nothing else live |

Enforced in `PlanManager.validate`. The fast LLM literally cannot rewrite the success predicate.

---

