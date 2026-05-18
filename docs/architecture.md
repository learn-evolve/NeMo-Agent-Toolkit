# Architecture

How the pieces fit. One ASCII diagram + the rules each tier follows.

## The three tiers

```
┌──────────────────────────────────────────────────────────────────────────┐
│  HIGH  (Claude Opus 4.7, on-demand)                                      │
│  ─────────────────────────────                                           │
│   high-planner      ── emits TrialSpec via emit_trial tool               │
│   high-postmortem   ── summary.md + proposal.md + proposal.diff per trial│
│   high-skill-author ── writes a new ~/skills/<name>/skill.py             │
└──────────────────────────────────────────────────────────────────────────┘
                                       ▲
                                       │ ctl.plan.*  evt.log
                                       │
┌──────────────────────────────────────────────────────────────────────────┐
│  MID  (Claude Haiku 4.5, ~2 Hz)                                          │
│  ──────────────────────────────                                          │
│   mid-corrector   ── tool-use: propose_amend(op, target, value) | skip   │
│                      streams reasoning to evt.annotate                   │
│                      drops in-flight call when newer tick arrives        │
└──────────────────────────────────────────────────────────────────────────┘
                                       ▲
                                       │ obs.*  ctl.trial.result  evt.log
                                       │
┌──────────────────────────────────────────────────────────────────────────┐
│  LOW  (Python, deterministic, single-tick latency)                       │
│  ──────────────────────────────────────────────                          │
│   low-ingest      ── psubscribe("*"); dispatch per routes.yaml           │
│   low-executor    ── validate PlanAmend against schema → ROS bridge      │
│   log-stream      ── owns runs/<trial>/  (9-file canonical layout)       │
│   bag-recorder    ── ros2 bag per trial → runs/<trial>/bag/              │
│   episode-close   ── finalize trial dir, write index.json                │
│   bt-runner       ── tick a JSON tree via py_trees                       │
│   bt-author       ── stub: edit a tree, emit JSON Patch                  │
│   online-planner  ── one tick of point-to-point planning → act.cmd       │
│   observe, reset  ── single-shot grounding skills                        │
└──────────────────────────────────────────────────────────────────────────┘
                                       │
                                       │  obs.*  act.cmd  (Redis bus)
                                       ▼
                              ┌────────────────────┐
                              │  obs_bridge (ROS2) │  innate-os/ros2_ws
                              │  Redis ↔ ROS pipes │
                              └────────────────────┘
                                       │
                                       ▼
                                   the robot
```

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
├── env.sh, setup.sh, requirements.txt, README.md, CLAUDE.md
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
