# Agents reference

LLM-driven agents live at `~/agents/<name>/` with this layout:

```
~/agents/<name>/
├── AGENT.md           # frontmatter + role + invocation contract
├── agent.py           # single-file entry point (Anthropic SDK)
├── prompts/           # system / tool-use prompts (markdown)
├── tools/             # tool input_schema JSON (for tool-use)
├── success/, failure/ # exemplars
```

| Agent | Status | Tier | Backend | When |
|---|---|---|---|---|
| `high-planner` | real (untested in production loop) | HIGH | Claude Opus 4.7 | One-shot when `runs/plans/<exp>.json` is empty (`if-no-plan` route) or after 3-streak of plan rejections |
| `high-postmortem` | real | HIGH | Claude Opus 4.7 | One-shot on every `ctl.trial.stop` |
| `high-skill-author` | **stub** (Phase A) | HIGH | (none yet) | Triggered after 5-streak of `evt.attempt.failure`; Phase A just logs invocations |
| `mid-corrector` | real | MID | Claude Haiku 4.5-20251001 | Continuous serve loop at `HARNESS_PLAN_AMEND_HZ` (default 2 Hz) |
| `mid-skill-tester` | real (subprocess executor) | MID | (none) | Reads plan JSON, publishes `ctl.trial.start/go/stop` per trial |

## Detail

### high-planner

Receives a **PlanRequest** (defined by `contracts/plan_request.schema.json`):

```json
{
  "goal": {
    "intent": "pick a red block from the table",
    "success_criteria": ["3 consecutive trials succeed", "no fall events"],
    "constraints": ["arm speed ≤ 0.3 m/s"]
  },
  "initial_plan": null,
  "log_chunk": {
    "events":      [...],      // recent evt.log
    "annotations": [...],      // recent mid/high CoT
    "last_results": [...],     // recent trial outcomes
    "vision":      {...},      // latest per-camera detections
    "cloud_action": {...},     // last UniNavid action
    "target_pose": {...},      // last arm goal
    "arm_planner_status": "..."
  },
  "available_skills": ["pick_block", "reset", "observe", ...],
  "n_trials": 5,
  "n_chains_per_trial": 3,
  "diversify": true
}
```

Forced tool surface: must call `emit_trial(...)` exactly once per trial. Tool schema *requires* `success_criteria: [string]` per step and `timeout_s` per step (default 30 / trial default 60). The contract is good — but as of audit (2026-05-18) the planner has never produced real output to disk: all `runs/plans/*.json` are empty arrays. Either it's never been invoked end-to-end or the trigger conditions haven't fired. See [`troubleshooting.md`](troubleshooting.md).

System prompt: `~/agents/high-planner/prompts/plan.md`. Read it before authoring real goals.

### high-postmortem

Receives the trial dir on `ctl.trial.stop` and produces **three** artifacts via three sequential tool calls in one Claude call:

| Tool | Output |
|---|---|
| `summarize` | `summary.md` — short markdown citing specific log lines |
| `propose` | `proposal.md` — recommendation: change a parameter, swap a skill, abort, etc. |
| `diff` | `proposal.diff` — unified diff (or `""` if no code change warranted) |

A fourth tool `propose_tree_edit` is available for BT-aware proposals (emits a JSON Patch against the active tree, not a code diff).

System prompt: `~/agents/high-postmortem/prompts/postmortem.md`. Inputs include trial spec, outcome, log tail, actions tail, CoT excerpts.

Auditable: after a real trial runs, you should see `summary.md`, `proposal.md`, `proposal.diff` inside the trial dir. `episode-close` waits up to 5s for these before declaring the trial finalized; the janitor pushes them to HF as part of the trial bundle.

### high-skill-author *(stub)*

Phase A: subscribes to `ctl.agent.high-skill-author.invoke`, logs each call as `skill.authored.skipped`, narrates `invokes_received`. No skill files are actually written.

Phase B will: receive a failure-context bundle, dispatch to Claude (Haiku for nudges, Opus for full rewrites via `author_skill` tool), write `~/skills/<name>/{SKILL.md, skill.py}` with the canonical Success/Failure/Metrics docstring, commit to the bot-color skills repo, and produce a parent-chain manifest line.

Triggered today by the `evt.attempt.failure` 5-streak route in `routes.yaml`.

### mid-corrector

The fast tactical layer. **Already fully wired and exercised** — this is the one HIGH/MID agent that does real work today.

```
┌─ tick loop (HARNESS_PLAN_AMEND_HZ = 2 Hz default) ────────────────┐
│  snapshot buffer (last 32 evt.log + 4s proprio + latest vision)   │
│  spawn worker thread:                                             │
│     anthropic.messages.stream(                                    │
│         model="claude-haiku-4-5-20251001",                        │
│         system=SYSTEM (cached),                                   │
│         tools=[propose_amend, skip_tick] (cached),                │
│         tool_choice={"type": "any"},                              │
│         cache_control={"type": "ephemeral"},                      │
│     )                                                             │
│  stream text + input_json deltas → evt.annotate (kind=cot)        │
│  on terminal:                                                     │
│     propose_amend → publish ctl.plan.amend                        │
│     skip_tick     → no publish                                    │
│  if next tick fires while we're still running → cancel us         │
└───────────────────────────────────────────────────────────────────┘
```

The Haiku swap (from a previous OpenAI-codex backend) was load-bearing: the prompt cache makes per-tick cost ~0.1× input price after warmup, and the deferred import keeps startup under 0.4s (so the test-cycle's serve smoke succeeds).

Two channels of output:
- `evt.annotate kind=cot` — token-by-token streaming of the model's reasoning + the tool-input-json being written. Visible in `narration.jsonl` and on the bus.
- `ctl.plan.amend` — the structured PlanAmend; low-executor validates and decides applied/rejected.

System prompt: `~/agents/mid-corrector/prompts/system.md`. Defines tier model, what the model sees, and calibration rules (skip-tick is the right answer most of the time).

### mid-skill-tester

Trial executor. Reads a plan JSON, publishes `ctl.trial.start / .go / .stop` per trial, listens for `obs.*` and `ctl.plan.amend` between. Today: `run <plan>` walks the plan and publishes lifecycle events without actually driving the bot. Phase B will route `act.cmd` from the inner attempt loop.

```sh
python3 ~/agents/mid-skill-tester/agent.py serve            # subprocess
python3 ~/agents/mid-skill-tester/agent.py run <plan.json>  # one-shot
```

## Adding a new agent

```sh
harness agents-share new <name>     # scaffolds ~/agents/<name>/{AGENT.md, agent.py, prompts/, tools/, ...}
$EDITOR ~/agents/<name>/agent.py    # implement
harness test-cycle --only <name>    # smoke
```

The `mid-corrector` is the cleanest reference: deferred Anthropic import, forced tool use, prompt caching, worker-thread cancellation, narration via `harness.narration.Narration`. Copy that shape.

If the agent is meant to be triggered by a bus event, add to `routes.yaml`:

```yaml
routes:
  "ctl.my.invoke":
    - my-agent
  "evt.something":
    - on-streak: { count: 5, target: my-agent }

targets:
  my-agent: { kind: agent, name: my-agent, mode: subprocess }
```
