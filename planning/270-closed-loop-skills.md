# 38. Closed-loop skills — the standard pattern (retry by default)

The shift: **the skill is the loop**, not a passive plan that something else executes. Skills perceive, plan, act, check, and retry on their own — deterministically. The fast LLM offers residual tweaks; Claude is consulted only when the loop gets stuck.

This matches Voyager / Code-as-Policies. It makes failure recovery *the default behavior*, not a bolt-on.

### 38.1 Skill ABC

```python
class Skill(Protocol):
    name: str
    requires: SkillRequires            # {peer: "solo"|"worker_only", uses: ["vlm","fast_llm"]}
    retry_policy: RetryPolicy           # see §38.4
    sub_strategies: list[str]           # ordered list of named approaches

    def setup(self, ctx: SkillContext) -> None: ...
    def teardown(self, ctx: SkillContext) -> None: ...

    # Called every fast-loop tick during an attempt:
    def perceive(self, obs: Obs) -> Perception: ...
    def plan(self, perc: Perception, attempt: int, strategy: str) -> AttemptPlan: ...
    def act(self, plan: AttemptPlan, obs: Obs) -> Action | Done: ...
    def success(self, obs: Obs, perc: Perception) -> bool: ...
    def failure(self, obs: Obs, perc: Perception) -> str | None: ...

    # Called once per attempt boundary:
    def on_attempt_end(self, outcome: AttemptOutcome) -> RetryDecision: ...
```

`Done` ends the attempt successfully. Returning an `Action` while `success(...)` is false continues the loop. Returning `None`/`Action` while `failure(...)` returns a non-None reason ends the attempt as failed.

### 38.2 Grasp skill as the canonical example

```python
class GraspLoop(Skill):
    name = "grasp_loop"
    sub_strategies = ["top_down", "side_pinch", "scoop"]

    def perceive(self, obs):
        return {
            "obj_pose": self.detector.detect(obs.images.cam_1, target=self.target_class),
            "ee_pose": fk(obs.qpos),
            "gripper": obs.gripper_state,
        }

    def plan(self, p, attempt, strategy):
        # Pseudo-random perturbation grows with attempt index.
        scale = min(attempt, 5) * 0.02
        offset = np.random.uniform(-scale, scale, 3)
        return AttemptPlan(
            target=p["obj_pose"].translate(offset),
            approach_height=0.10 - attempt * 0.005,
            strategy=strategy,
            speed=0.5 + (attempt * 0.05),     # try faster if slow keeps failing
        )

    def act(self, plan, obs):
        # Pure state machine — no LLM.
        if not at_approach(obs, plan): return move_to_approach(plan)
        if not above_target(obs, plan): return move_above_target(plan)
        if not gripper_open(obs):       return open_gripper()
        if not at_target(obs, plan):    return descend_to_target(plan)
        if not gripper_closed(obs):     return close_gripper()
        if not lifted(obs):             return lift(plan)
        return Done()

    def success(self, obs, p):
        return obs.gripper_force > 0.5 and lifted_above(obs, 0.08)

    def failure(self, obs, p):
        if gripper_closed(obs) and obs.gripper_force < 0.3: return "empty_close"
        if abs(obs.ee_pose.z - p["obj_pose"].z) > 0.20:     return "overshoot"
        if no_progress(obs, window_s=3.0):                  return "stuck"
        return None

    def on_attempt_end(self, outcome):
        if outcome.success:
            return RetryDecision(retry=False)
        if outcome.attempt < 3:                       # mechanical retry
            return RetryDecision(retry=True)
        if outcome.attempt < 6:                       # try next sub-strategy
            return RetryDecision(retry=True,
                                 strategy=next_strategy(self.sub_strategies, outcome.strategy))
        if outcome.attempt < self.retry_policy.llm_hint_after:
            return RetryDecision(retry=True, strategy=outcome.strategy,
                                 perturbation_scale=1.5)
        # Stuck — ask Claude for a strategy hint
        hint = claude.hint(self, outcome.history)
        return RetryDecision(retry=True, strategy=hint.strategy,
                             perturbation=hint.perturbation)
```

The fast LLM does NOT appear in `act()`. It can appear in two places:

1. **As a residual on `Action`** (opt-in per skill via `requires.uses=["fast_llm"]`). Wraps `act()`'s output: given the candidate Action + current obs + recent peer narration, propose at most a small delta.
2. **In `plan()`** (opt-in). The skill's deterministic plan is augmented by an LLM-suggested tweak (e.g., approach angle).

If the skill doesn't opt in, no LLM runs in-loop. Pure code, deterministic, fast.

### 38.3 Trial runner becomes a thin shell

```python
def run_trial(trial: TrialSpec):
    skill = load_skill(trial.skill)
    skill.setup(ctx)
    attempts = []
    started = now()
    while True:
        outcome = run_attempt(skill, ctx, attempt_idx=len(attempts))
        attempts.append(outcome)
        decision = skill.on_attempt_end(outcome)
        if not decision.retry: break
        if len(attempts) >= env.SKILL_MAX_ATTEMPTS: break
        if now() - started > env.SKILL_TRIAL_TIMEOUT_S: break
        prepare_for_retry(decision)            # retreat, perturb conditions
    skill.teardown(ctx)
    write_trial_result(trial, attempts)

def run_attempt(skill, ctx, attempt_idx):
    plan = None ; perception = None
    until_t = now() + env.SKILL_ATTEMPT_TIMEOUT_S
    while now() < until_t:
        obs = latest_obs()
        perception = skill.perceive(obs)
        if plan is None:
            plan = skill.plan(perception, attempt_idx, ctx.strategy)
        if skill.success(obs, perception): return Outcome.success(plan)
        if (r := skill.failure(obs, perception)): return Outcome.failure(r, plan)
        action = skill.act(plan, obs)
        if isinstance(action, Done): return Outcome.success(plan)
        if "fast_llm" in skill.requires.uses:
            action = fast_llm.residual(action, obs, plan, recent_peer_narration())
        bridge.send(action)
        wait_to_next_tick()
    return Outcome.timeout(plan)
```

This is ~50 lines. The complexity lives in the skill, where it belongs.

### 38.4 RetryPolicy

```python
@dataclass
class RetryPolicy:
    max_mechanical:        int   = 3
    max_with_substrategy:  int   = 6
    llm_hint_after:        int   = 5
    perturb_xy_m:          float = 0.02
    perturb_yaw_rad:       float = 0.10
    perturb_scale_grows:   bool  = True
    retreat_m:             float = 0.10
    reset_between_attempts: bool = False     # call skill's reset.py before each retry
    max_total_attempts:    int   = 20
    attempt_timeout_s:     float = 30.0
    trial_timeout_s:       float = 180.0
```

Defaults from `.env` (see `HARNESS_RETRY_*`). Skill metadata.json overrides selectively.

### 38.5 Three retry tiers (what actually happens at attempt N)

```
N=1            attempt 0 (base plan, no perturbation)
N=2..3         mechanical retry: same strategy, growing random perturbation, retreat first
N=4..6         sub-strategy switch (skill cycles `sub_strategies`)
N=7..K         LLM hint: claude.hint() returns {strategy, perturbation, rationale}
                (capped at one Claude call per trial under cost guard)
N>K            give up; trial outcome = failure_max_retries
```

A trial succeeds when any attempt fires `success()`. All attempts are logged.

### 38.6 What the LLM hint looks like

Between attempts, the trial runner can request a hint:

```jsonc
// claude.hint(skill_name, attempt_history, recent_perceptions)
{
  "rationale": "attempts 4-6 all failed at 'empty_close' with side_pinch — object is wider than gripper from that angle. Try top_down with a wider initial pre-grasp.",
  "strategy":  "top_down",
  "perturbation": { "pre_grasp_width": 0.06, "approach_height": 0.13 },
  "stop_after":  3
}
```

This is a Haiku call (fast + cheap) by default; escalates to Opus only if the attempt history exceeds a complexity threshold. Each hint costs ~$0.001 if budgeted.

### 38.7 Refinement after success

Once `success()` fires, by default we run *refinement passes* before declaring victory:

```
attempt N: SUCCESS
  → refine_pass 1: same plan, slightly perturbed initial conditions (robustness)
  → refine_pass 2: shorter trajectory (efficiency: lower speed → cut waypoints)
  → refine_pass 3: smoother trajectory (lower jerk)
  → refine_pass 4: success-from-harder-pose
  → refine_pass 5: success-from-noisier-perception
```

Settable via `HARNESS_REFINE_PASSES`. We keep only the best trajectory across the original success + refinements as the canonical `episode.h5` for HF push. Failed refinements are logged as additional attempts but don't change the trial outcome.

Why refine: a one-off success has a coin-flip chance of generalizing. Five forced-perturbation successes give a much better policy distillation.

### 38.8 Per-attempt logging

Each attempt is its own row in `attempts.jsonl`:

```jsonc
{
  "attempt": 4,
  "outcome": "failure",  "reason": "empty_close",
  "strategy": "side_pinch",
  "plan": { "target":[0.31,-0.11,0.05], "approach_height":0.09, "speed":0.7 },
  "perturbation": { "xy":[0.008,-0.012], "yaw":0.02 },
  "duration_s": 18.4,
  "ticks": 184,
  "fast_llm_residuals": 12,
  "peer_narrations_consumed": 0,
  "trajectory_hash": "sha1:…"
}
```

Plus per-attempt sidecars: `attempts/<N>.h5` (full HDF5), `attempts/<N>.actions.jsonl`, etc. The canonical `episode.h5` is the **best** attempt — either the (refined) success, or for failed trials the highest-`max_progress` attempt (so the consolidator has something to look at).

### 38.9 Why this beats "Claude orchestrates retries"

- **No LLM latency in the inner loop.** Most retries are mechanical and complete in seconds.
- **Deterministic and replayable.** Same skill + same seed = same retry sequence.
- **LLM intelligence is reserved for impasses**, not used for routine bookkeeping.
- **Generalizes across skills.** Every skill gets perturbations + sub-strategies + LLM-hint-when-stuck for free.

### 38.10 Skill metadata.json (extended)

```jsonc
{
  "name": "grasp_loop",
  "type": "closed_loop",
  "requires": { "peer": "solo", "uses": ["vlm","fast_llm"] },
  "retry_policy": {
    "max_mechanical": 3, "max_with_substrategy": 6,
    "llm_hint_after": 5, "max_total_attempts": 12,
    "perturb_xy_m": 0.025, "retreat_m": 0.08
  },
  "sub_strategies": ["top_down","side_pinch","scoop"],
  "success_criteria_ref": "skills/grasp_loop/success.py:succeeded",
  "execution": { "model_type": "closed_loop", "start_pose": [...], "end_pose": [...] }
}
```

Backwards compatible: existing innate-os fields (`execution.model_type`, `start_pose`, etc.) stay.

---

