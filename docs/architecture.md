# Architecture

How the pieces fit. The harness has three concurrent tiers; they talk
on the Redis bus and on ROS2 topics. **No tier drives another** — they
are peers reacting to messages.

## The three tiers (concurrent peers, not a pipeline)

```
╔══════════════════════════════════════════════════════════════════════════╗
║ TIER 3 — Skill-author cloud loop (Claude Opus 4.7, on-demand)            ║
║ ─────────────────────────────────────────────────────────────            ║
║   high-skill-author ── writes new ~/skills/<name>/{SKILL.md, skill.py}   ║
║                        or amends a subtree on evt.attempt.failure streak ║
║   high-postmortem   ── per-trial summary.md / proposal.md / proposal.diff║
║   high-planner      ── (mostly idle in the continuous model)             ║
║   mid-corrector     ── ~2 Hz: proposes ctl.plan.amend from rolling buffer║
╚══════════════════════════════════════════════════════════════════════════╝
                ▲                                            │
                │ evt.attempt.failure (streak)               │ amends
                │ evt.task.progress (buffer)                 ▼
                │ ctl.task.complete (buffer)            ctl.plan.amend
                │
╔══════════════════════════════════════════════════════════════════════════╗
║ TIER 2 — BT planner (bt-runner; one process)                             ║
║ ─────────────────────────────────────────                                ║
║                                                                          ║
║   The BT SIGNALS the continuous planner and OBSERVES its events.         ║
║   It NEVER calls a blocking pick/arm/perception skill leaf.              ║
║                                                                          ║
║   emit:  bus_emit ctl.task.set  / ctl.goal.override                      ║
║          bus_emit ctl.trial.start / ctl.trial.go / ctl.trial.stop        ║
║   obs:   bus_wait ctl.task.complete (with match: focus=<color>)          ║
║          bus_wait evt.task.progress / evt.stuck.detected                 ║
║                                                                          ║
║   Composed via subtrees:                                                 ║
║     root.json    → observe-once + parallel { low-ingest, trial-loop,     ║
║                                              janitor, harvest }          ║
║     trial-loop   → set task, start trial, wait on completion, stop trial ║
╚══════════════════════════════════════════════════════════════════════════╝
                ▲                                            │
                │ ctl.task.complete                          │ ctl.task.set
                │ evt.task.progress / evt.stuck.detected     │ ctl.goal.override
                │                                            ▼
╔══════════════════════════════════════════════════════════════════════════╗
║ TIER 1 — Continuous planner (long-running, concurrent peer services)     ║
║ ─────────────────────────────────────────────────────────────            ║
║                                                                          ║
║   These are the REAL planner. They run forever and react to small bus    ║
║   messages. `harness up continuous` starts them as a group.              ║
║                                                                          ║
║   goal_router         redis ctl.goal.override+ctl.task.set →             ║
║                       ROS /arm_goal, /task/prompt,                       ║
║                       /arm_goal_override_active                          ║
║   task_supervisor     color-cycle state machine; emits ctl.task.set,     ║
║                       evt.task.progress, ctl.task.complete               ║
║   task_filter_node    YOLO Detection3DArray → /arm_goal,                 ║
║                       gated by /task/prompt and the override-active      ║
║                       hold so it does not clobber overrides              ║
║   sampling_controller MPPI rollouts toward /arm_goal → /ik_delta +       ║
║                       /mars/arm/goto_js (search disabled — perception is ║
║                       the goal source)                                   ║
║   base_explore        nudges /cmd_vel toward detections (slew-limited)   ║
║   vlm_depth_guide     detects EE-stuck while a target is held; asks the  ║
║                       claude-shim for a Cartesian correction; publishes  ║
║                       ctl.goal.override                                  ║
║   perception_bridge   cloud-perception (innate-cloud) ↔ ROS bridge       ║
║   innate_logger       structured event logger                            ║
║   innate_uninavid     navigation safety layer (/cmd_vel → /cmd_vel_scaled)║
║   innate_training_node training job management                           ║
║                                                                          ║
║   Plus low-tier infra: low-ingest, low-executor, log-stream,             ║
║                        bag-recorder, episode-close.                      ║
╚══════════════════════════════════════════════════════════════════════════╝
                ▲                                            │
                │ obs.* (proprio, image)                     │ act.cmd, /cmd_vel,
                │                                            │ /mars/arm/goto_js
                │                                            ▼
                              ┌────────────────────┐
                              │  obs_bridge (ROS2) │  innate-os/ros2_ws
                              │  Redis ↔ ROS pipes │
                              └────────────────────┘
                                       │
                                       ▼
                                   the robot
```

The previous version of this diagram drew the tiers as a downward
pipeline with directional arrows. That was misleading: every tier is a
peer on the bus, and the arrows above show *which channels each tier
emits* and *which it subscribes to*. The same channel (e.g.
`ctl.task.complete`) appears on both sides because tier-2 emits it via
task_supervisor (a tier-1 service) and tier-3 reads it from a buffer.

## Tier rules

**HIGH** — invoked on threshold events, not every tick:
- `if-no-plan: high-planner` route fires when a trial starts and `runs/plans/<exp>.json` is empty.
- `on-streak: {count: 5, target: high-skill-author}` route fires after 5 consecutive `evt.attempt.failure` events.
- `on-streak: {count: 3, target: high-planner}` fires after 3 consecutive `ctl.plan.rejected`.
- `high-postmortem` fires on every `ctl.trial.stop`.

Cost-aware: long context windows, slow latency, expensive. Outputs are *artifacts* (TrialSpec, proposal.md, new skill files) — not real-time decisions.

**MID** — runs every tick of every active trial:
- `mid-corrector` subscribes to `ctl.agent.mid-corrector.buffer` (filled by low-ingest with the rolling `obs.*` / `evt.log` window).
- Each ~2 Hz tick: snapshot the buffer, dispatch a Haiku call in a worker thread, drop the previous call if it hasn't finished.
- Forced tool use: must call exactly one of `propose_amend` (publishes `ctl.plan.amend`) or `skip_tick` (no-op).
- System prompt + tool definitions are cached via `cache_control: ephemeral`.

**LOW** — sub-millisecond, no LLM:
- Single source of truth for the bus: `contracts/routes.yaml`. `low-ingest` reads it and dispatches every message to the listed targets.
- Three target modes: `in_process` (synchronous call to `skill.handle()`), `in_thread` (worker thread), `subprocess` (spawn agent serve loop).
- `log-stream` owns `runs/<trial>/` — nothing else writes there directly except `bag-recorder` (which adds `bag/`) and the janitor (markers + `index.json`).

## The orchestration tree

py_trees engine; JSON-authored; LLM-editable. See [`orchestration.md`](orchestration.md) for the full root walkthrough.

```
root (sequence)
├── evt.root.start                       # marker
├── observe-once                         # subtree — initial ground state
├── parallel (success_on_one)            # ⇐ the trio
│   ├── ingest-daemon  (low-ingest)      # bus router
│   ├── trial-loop     (subtree)         # one trial at a time
│   └── janitor        (subtree)         # hourly push-and-prune
└── evt.root.done
```

## The bus

Redis pub/sub. Channel namespaces:

| Glob | Owners | Volume |
|---|---|---|
| `obs.*` | obs_bridge publishes, log-stream + mid-corrector subscribe | high (50 Hz proprio, 30 Hz vision) |
| `act.*` | skills publish, low-executor forwards to ROS | medium (10–50 Hz) |
| `evt.log` | every component | medium |
| `evt.annotate` | LLM agents publish CoT chunks; log-stream subscribes | bursty |
| `ctl.trial.{start,go,stop,result}` | bt-runner / orchestrator emits, multiple subscribe | low |
| `ctl.plan.{amend,applied,rejected,current}` | mid → low-executor; postmortem amends | low |
| `ctl.bt-author.{request,reply}` | bt-runner → bt-author | low |
| `ctl.agent.<name>.{buffer,invoke}` | low-ingest fills, agents drain | medium |
| `swarm.narration.{text,numeric}` | every skill/agent via `harness.narration.Narration` | bursty |

See `contracts/channels.yaml` for the authoritative shape.

## Data flow per trial

```
1. trial-loop subtree: emit ctl.trial.start
   ─→ log-stream opens runs/exp-<id>/trials/<id>/
   ─→ bag-recorder spawns `ros2 bag record` → runs/.../bag/
   ─→ if-no-plan: spawn high-planner (only if no plan exists)

2. bt-runner ticks skill chain
   ─→ each skill publishes act.cmd
   ─→ obs_bridge forwards to ROS, returns obs.* readings
   ─→ log-stream writes to log.jsonl + actions.jsonl + episode.h5

3. mid-corrector ticks at 2 Hz alongside
   ─→ reads buffer, may emit ctl.plan.amend
   ─→ low-executor validates + writes params:<skill>.<slot> (planned)

4. trial-loop emits ctl.trial.stop
   ─→ log-stream finalizes sidecars + episode.h5
   ─→ bag-recorder SIGINTs ros2 bag, waits for metadata.yaml → writes bag.READY
   ─→ high-postmortem runs → writes summary.md / proposal.md / proposal.diff
   ─→ episode-close waits for both, writes index.json, narrates episode.push.deferred

5. (Hours later) janitor tick fires
   ─→ scans runs/ for trial dirs older than min_age_s
   ─→ Phase 1: upload_folder() → writes .hf_pushed
   ─→ Phase 2: list_repo_files() confirms → writes .hf_verified
   ─→ Phase 3: deletes bag/ + h5 (failures only) + truncates jsonl > 1MB → writes .pruned
   ─→ index.json refreshed after each phase

The trial dir locally still has:
   trial.json, index.json, .hf_pushed, .hf_verified, .pruned (markers + tombstone)
   episode.h5 (kept for successes only)
   *.jsonl (head/tail kept; large bodies truncated)
On HuggingFace:
   <repo>/exp-<id>/<trial-id>/  (full bundle: bag, h5, all sidecars, index.json)
```

## What lives where on disk

```
~/.learning-harness/
├── bin/                # harness, claude-shim, hf_push.py, test-cycle
├── cmd/{install,learn,refs,stack}/   # subcommand dispatchers
├── contracts/          # bus schemas + YAML (events, routes, channels, bt, policy)
├── docs/               # this directory
├── env.sh, setup.sh, pyproject.toml, uv.lock, .python-version, README.md, CLAUDE.md
├── learning-harness/   # JSON behavior tree definitions (LLM-editable)
│   ├── root.json
│   ├── smoke-root.json
│   ├── subtrees/{observe-once, trial-loop, janitor}.json
│   └── meta/refine.json
├── oe-skills/{plan, stuck}/      # harness-authored OpenEvolve programs
├── pylib/harness/                # python package on PYTHONPATH
│   ├── bt_compile.py             # JSON → py_trees
│   ├── trial_index.py            # write index.json
│   ├── narration.py              # bus-publishing logger
│   └── validators.py             # ok/reason validators
├── runs/                         # per-trial output (owned by log-stream)
├── shlib/{common.sh, shell.sh}   # sourced bash helpers
├── state/{agents, logs, secrets, snapshots, …}  # mutable runtime state
└── vendor/{openevolve, act, graspgen, …}        # vendored upstream clones

~/skills/                          # per-bot-color git repo (low-tier skills + bt-runner)
~/agents/                          # per-bot-color git repo (HIGH/MID agents)
~/innate-os/                       # the robot OS — frozen primitives, ros2_ws/
```

## What's stubbed today

| Component | Real or stub? |
|---|---|
| `high-skill-author` | **stub** — logs invocations only; Phase B writes real skills |
| `bt-author` | **stub** — returns empty JSON Patch; v2 wires Haiku |
| `low-executor` ROS bridge | **stubbed forward** — validates PlanAmend; doesn't yet republish act.cmd to ROS |
| Everything else | real |

See [`agents.md`](agents.md) + [`skills.md`](skills.md) for per-component status.
