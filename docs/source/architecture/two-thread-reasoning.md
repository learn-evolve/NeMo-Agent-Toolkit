# Two-thread reasoning

## Motivation

The previous architecture had three problems that compound during long
robot trials:

1. **The behavior-tree thread also did slow LLM thinking.** `prompt_refine`
   (~120 s) and `plan_synth` (~150 s) were authored as BT subprocess
   leaves; the entire BT branch pinned itself for the whole OE budget,
   preventing concurrent reaction.
2. **The "live" replanner (`mid-corrector`) ran at 0.05 Hz** (every 20 s)
   and frequently dropped its in-flight LLM call when a new tick
   arrived. Per the legacy `pylib/.../mid-corrector` (now in git
   history), this manifested as `mid.dropped`/`stale_in_flight` events.
3. **There was no separation between "small live patch" and "full
   rewrite experiment"**, so the same agent tried to do both and was
   bad at both.

The new architecture splits these into two threads with sharply
different latency budgets and different artifact shapes.

## Architecture

```{mermaid}
flowchart TB
  Bus[Redis bus unchanged]
  BTRunner[behavior_tree_runner external in skills]

  subgraph harness [".learning-harness new"]
    direction LR
    Bridge[harness_core bridge + bus + bt_observer]

    subgraph fast [Fast loop 2 to 5 Hz]
      LiveReplanner[live_replanner workflow]
    end

    subgraph slow [Slow loop seconds to minutes]
      Triggers[trigger_aggregator]
      Window[window_capture]
      Rewriter[experiment_rewriter workflow]
      OE[harness_oe runner]
      Tester[skill_tester workflow]
      Registry[(harness_registry SQLite)]
      Promotion[promotion gate]
    end

    Planner[planner workflow]
    Postmortem[postmortem workflow]
    Corrector[corrector subagent of rewriter]
    Narrator[narrator workflow]
  end

  BTRunner -->|"evt.attempt evt.bt"| Bus
  Bus --> Bridge
  Bridge --> LiveReplanner
  LiveReplanner -->|"ctl.plan.amend small patch"| Bus
  Bus --> BTRunner

  Bus -->|"trigger 1: 5x evt.attempt.failure"| Triggers
  Bus -->|"trigger 2: ctl.trial.stop"| Triggers
  Bus -->|"trigger 3: ctl.voice.task experiment"| Triggers
  Triggers -->|"priority budget"| Window
  Window -->|"30s of bus snapshot"| Rewriter
  Rewriter --> OE
  OE -->|"tree or skill"| Tester
  Tester --> Registry
  Registry --> Promotion
  Promotion -->|"if score gt current"| Bus
  Bus -->|"evt.tree.promoted evt.skill.promoted"| BTRunner
```

## Thread 1 — `live_replanner`

| Property         | Value |
|------------------|-------|
| Tick rate        | 2-5 Hz (event-driven on `obs.* coalesced`) |
| Latency budget   | 500 ms hard, 250 ms soft |
| LLM              | nano-class (`gpt-5.5-medium` or `claude-4-sonnet` via fast shim) |
| Max output tokens | 256 |
| Inputs           | `obs.* (coalesced, 5 Hz)`, `evt.bt.*`, `evt.attempt.*`, `ctl.plan.current` |
| Outputs          | `ctl.plan.amend` only |
| Persistence      | **None** (no disk, no subprocess) |
| Failure mode     | Drop the tick. Never block. |

The live replanner exists to absorb small disturbances inside an
ongoing attempt — an unexpected obstacle, a slightly wrong grasp
target, a perception flicker — by emitting a single delta to the
running plan via `ctl.plan.amend`, which `/home/jetson1/skills/low-executor`
already consumes.

It is intentionally too small to attempt anything ambitious. Anything
that wants disk, OE, or a multi-step decision is the rewriter's job.

## Thread 2 — `experiment_rewriter`

| Property       | Value |
|----------------|-------|
| Triggers       | 5x `evt.attempt.failure` (streak) OR `ctl.trial.stop` (every episode) OR `ctl.voice.task` with experiment intent |
| Latency budget | Per-trigger; defaults: streak 120 s, episode 300 s, operator 60 s |
| LLM            | Multi-role: `analyzer: haiku`, `proposer: sonnet`, `validator: nano` |
| Inputs         | Captured 30 s window of `obs.*`, `evt.*`, `act.*`, `evt.bt.*` |
| Outputs        | Registry entry (status=`proposed` -> `tested` -> `promoted`/`rejected`) and on promotion an `evt.{tree,skill}.promoted` event |
| Persistence    | Window dirs under `runs/<exp>/windows/<id>/`; registry rows in `runs/registry.db`; promoted artifacts under `trees/promoted/` or external skills with version directories |
| Failure mode   | Roll back to `status=rejected`; emit `evt.rewrite.failed`; keep the window for offline review |

Pipeline:

1. **`trigger_aggregator`** subscribes the three trigger channels,
   resolves priority + budget per kind.
2. **`window_capture`** snapshots a configurable window (default 30 s)
   of bus traffic.
3. **`oe_runner`** wraps `harness_oe.runner.run(project=...)` as an
   awaitable NAT function so the rewriter can cancel and retry.
4. **`skill_tester`** scores the candidate against
   `eval/scenarios.yaml` (per-skill) or the trial replay (per-tree).
5. **`harness_registry`** writes the row.
6. **Promotion gate** applies `eval_score > current * (1 + delta)`
   from `contracts/promotion.yaml` and emits the promoted-event.

## Separation rules

These are tripwires for design drift:

- **`live_replanner` never opens a subprocess.** If it needs to,
  the work belongs to the rewriter.
- **`experiment_rewriter` never publishes `ctl.plan.amend`.** Its
  output channel is the registry + promoted-event.
- **The BT runner never gets called directly by either thread.** Both
  publish on the bus and let the runner react.
- **Both threads consume `evt.bt.*` from `bt_observer`,** not the
  runner's internals.

## Implementation phases

See [AGENTS.md](../../../AGENTS.md). Threads land in Phase 3; the
registry lands alongside.
