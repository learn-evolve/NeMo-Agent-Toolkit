# Skill development loop — design

Goal: run an experiment of N trials against a skill, let mid (Claude Haiku)
and high (Claude Opus) tiers iterate on it, and end with a production-grade rewrite
that includes empirical takeaways. Every LLM message lands in a central
JSON-formatted directory; every artefact is pushed to HuggingFace.

## What's in place (turn 1)

- **JSON contracts** under `contracts/`:
  - `episode_message.schema.json` — universal envelope (`{ts, tier, agent,
    kind, exp_id, trial_id, trace_id, model, tokens, payload}`).
  - `plan_request.schema.json` — input to Claude planner (`{goal, initial_plan,
    log_chunk, available_skills, n_trials, n_chains_per_trial, diversify}`).
  - `plan_response.schema.json` — output (`{plan_id, exp_id, trials: [{
    trial_id, intent, skill_chain: [{skill, params, expected, success_criteria,
    timeout_s}], conditions, rationale, timeout_s}]}`).
  - `skill_version.schema.json` — per-version manifest with author, parent,
    diff_summary, takeaways, rating.
- **HF push utility** at `bin/hf_push.py` with subcommands `trial | skill |
  experiment | messages`. Wired into the CLI as `harness hf <sub>`.
- **Updated `high-planner`**:
  - New prompt template (`agents/high-planner/prompts/plan.md`) accepts the
    PlanRequest as JSON.
  - New `emit_trial` tool schema returns a TrialSpec with a `skill_chain`.
  - Every `plan.request` and every emitted `plan.response` is mirrored to
    `state/messages/<exp_id>/<trace_id>.jsonl` as an EpisodeMessage.
- **Skill versioning** via `harness skills version <name> bump|list|rate`:
  - `bump` snapshots `skill.py` + `SKILL.md` into `versions/v<NNN>/` with a
    manifest.json.
  - `rate` updates the manifest's `rating` field AND appends a row to
    `~/skills/<name>/leaderboard.jsonl`.
- **Central message dir**: `~/.learning-harness/state/messages/<exp_id>/`.
  Push to HF with `harness hf messages <exp_id>`.

## What's still to build (turn 2+)

### 1. `harness exp run` driver

A bash wrapper around the loop:

```sh
harness exp run \
  --skill reach-cube \
  --intent "Pick up red block, place in bin" \
  --trials 10 \
  --constraints "max wrist vel 1 rad/s" \
  [--push-each-trial] [--push-experiment]
```

Steps it performs:
1. Build a PlanRequest from `--intent`, `--constraints`, the current
   `versions/` rating table, the most recent `runs/exp-*/` log tail.
2. Publish on `ctl.agent.high-planner.invoke` (Claude generates plan).
3. Read `runs/plans/<exp_id>.json`; for each trial in the plan:
   - Iterate over `skill_chain` steps, publishing `ctl.trial.start` →
     `ctl.trial.go` → wait for `ctl.trial.stop` or step timeout.
   - Between steps, allow mid-corrector to publish amends; the executor
     either accepts or rejects.
4. After all trials: bump skill version with `harness skills version <s>
   bump`, then publish on `ctl.agent.high-skill-rewrite.invoke`.
5. Optionally `harness hf experiment <exp_id>` and `harness hf skill <s>`.

Lives at `lib/learn/exp.sh` (replace the current placeholder).

### 2. `high-skill-rewrite` agent

New agent at `~/agents/high-skill-rewrite/agent.py`:

- Subscribes to `ctl.agent.high-skill-rewrite.invoke`.
- Input payload: `{exp_id, skill, trials_to_review: [trial_id...]}`.
- Reads `state/messages/<exp_id>/*.jsonl` + each trial's annotations.jsonl
  + the current `~/skills/<skill>/skill.py`.
- Calls Claude with a prompt that asks for:
  - **Production-grade rewrite** of `skill.py` (saved to
    `versions/v<NEXT>/skill.py` first; promoted to `skill.py` only if rating
    suggests improvement).
  - **Updated SKILL.md** with a `## Takeaways` section.
  - **Manifest** entry conforming to `skill_version.schema.json` — author,
    parent, diff_summary, takeaways, rating.
- Mirrors all messages to `state/messages/<exp_id>/` as kind=`skill.rewrite`
  and kind=`episode.judgment`.

Route entry to add to `routes.yaml`:

```yaml
"ctl.trial.stop":
  ...existing...
  - on-streak: {count: 10, target: high-skill-rewrite}   # every 10 trials
```

### 3. `mid-corrector` randomization heuristics

The mid model already proposes PlanAmends. Add a small heuristic library at
`~/agents/mid-corrector/heuristics/`:

```
wrist_yaw_overshoot.py     # "block out of frame → rotate +N rad"
approach_speed_dampen.py   # "overshoot → cut max_vel by 30%"
camera_retreat.py          # "no obs → back off 10cm and re-observe"
...
```

Each heuristic is `def propose(snapshot: dict) -> Optional[dict]` returning a
PlanAmend candidate. The agent runs all heuristics each tick, and either:
- Uses the heuristic directly when confidence ≥ threshold, or
- Feeds the heuristic's suggestion + snapshot to Claude Haiku (via the
  mid-corrector tool-use loop) to produce a final PlanAmend with a rationale.

This is the "make sure wrist rotates more to get block in frame and make it
a general function" pattern.

### 4. Mid-tier emits EpisodeMessages too

Currently mid-corrector emits `ctl.plan.amend` directly. Extend it to also
mirror each amend to `state/messages/<exp_id>/` with kind=`amend.proposal`,
matched by an `amend.outcome` (from low-executor) keyed by trace_id.

### 5. Top-level message-mirror handler

Today, only `high-planner` writes to the central message dir. A small
in_process skill at `~/skills/message-mirror/` should subscribe to
`evt.annotate` + `ctl.plan.amend` + `ctl.plan.applied|rejected` and produce
the matching EpisodeMessage envelopes for any tier that doesn't write
directly.

## End-to-end flow (target)

```
operator: harness exp run --skill reach-cube --intent "pick & place" --trials 10
              │
              ├─→ build PlanRequest (goal, log_chunk, available_skills)
              │   write state/messages/<exp>/<trace>.jsonl kind=plan.request
              ├─→ publish ctl.agent.high-planner.invoke
              │       ↳ Claude streams ~10 emit_trial calls
              │         each → ctl.plan.current + state/messages... kind=plan.response
              │
              ├─→ for trial in plan.trials:
              │     publish ctl.trial.start → log-stream opens trial dir
              │     for step in trial.skill_chain:
              │         run step (skill subprocess)
              │         mid-corrector tick → ctl.plan.amend (Claude Haiku)
              │            ↳ low-executor → ctl.plan.applied|rejected
              │            ↳ mirror kind=amend.proposal + amend.outcome
              │         await step success_criteria or timeout
              │     publish ctl.trial.stop
              │     log-stream closes trial dir; episode-close pushes HF (if enabled)
              │
              ├─→ harness skills version reach-cube bump  (snapshots before rewrite)
              ├─→ publish ctl.agent.high-skill-rewrite.invoke {trials_to_review}
              │       ↳ Claude reads central messages + trial dirs
              │       ↳ produces skill.py rewrite + SKILL.md + takeaways + manifest
              │       ↳ mirror kind=skill.rewrite + kind=episode.judgment
              │
              └─→ harness hf experiment <exp_id>
                  harness hf skill reach-cube
                  harness hf messages <exp_id>
```

Every link in this chain is JSON-typed and bus-published; nothing is
pickled or in-memory-only.
