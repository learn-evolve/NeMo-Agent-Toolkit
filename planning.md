# Evolutionary Learning Harness — Plan

> Status: **draft for review** — no code written yet, decisions in §13 are open.
> Two-phase plan. Phase 1 lands entirely inside `~/.learning-harness`. Phase 2 touches `~/innate-os` and is restricted to `skills/`, `agents/`, and `ros2_ws/src/cloud/`.

---

## 0. Table of Contents

1. Goal
2. Existing pieces we plug into
3. Conceptual architecture
4. Loop timing & data flow
5. Transport (Redis pub-sub) & topic catalog
6. Phase 1 — `~/.learning-harness` changes
7. Phase 2 — `~/innate-os` changes (skills / agents / cloud only)
8. Schemas (Observation, Action, Plan, Trial, Episode, Experiment)
9. Evolutionary workflow & branching rules
10. External publishing (W&B / Hugging Face / rosbag storage)
11. Agent creation standard (how Claude births new agents)
12. Cloud refactor — VLM / VLA / FoundationPose
13. Open decisions for you to confirm
14. Implementation milestones (superseded by §22)
15. Risks
16. Bot-to-bot peer learning (multi-agent)
17. Self-fine-tuning the fast executor
18. Voice + always-on Claude user feedback
19. File-IPC for codex / claude / harness coordination
20. Anatomy-aware live-sweep & cord awareness
21. Updated risks (peer-bot, voice, self-FT, cord)
22. Multi-stage build plan (supersedes §14)
23. Updated open decisions (supersedes §13)
24. 10-agent parallel build matrix
25. Peer narration protocol
26. Local-LLM action template
27. Real-time tiers — the 10 ms correction reality
28. Plans as first-class versioned artifacts
29. Three-LLM orchestration (Claude / Codex / Ollama)
30. Failure-dominated learning
31. Episode annotations & session state
32. Logging templates v2
33. Open decisions (round 3)
34. The rule of the room (v2)
35. Interrupts — the authority model
36. Live Claude orchestration — `/loop`, `Monitor`, `schedule`
37. Streaming + adaptive planning at low latency
38. Closed-loop skills — the standard pattern (retry by default)
39. Hugging Face dataset & model schema
40. Safety policy presets — `minimal` is default
41. Setup file map (recap)

---

## 1. Goal

Stand up a harness that turns "I want a robot skill" into a closed evolutionary loop:

```
plan 50 trials → reset → execute → score → consolidate → propose new skill code → retrain (existing pipeline) → re-evaluate → PR
```

Two LLM tiers, deliberately decoupled by message bus:

- **Slow tier — Claude (cloud).** Designs experiments, judges episode outcomes, writes/edits skill code, opens PRs, generates new agents. Off the critical path of any single trial.
- **Fast tier — local LLM (on-Jetson).** Lives inside the tight execution loop. Sees streaming observations, the current skill's intended plan, and emits micro-corrections (a.k.a. "minor replan inside the skill"). Roughly 10 Hz.
- **Future tier — VLM/VLA (remote).** Provides semantic scene state and/or end-effector trajectories from a livestream. Stubbed everywhere; one bridge node when ready.

Everything orchestration- and observation-related lives in `~/.learning-harness`. The robot's source-of-truth code (skills, agents, cloud nodes) stays in `~/innate-os`.

---

## 2. Existing pieces we plug into (do not rebuild)

| Component                              | Location                                                        | Role we'll keep using                                                  |
| -------------------------------------- | --------------------------------------------------------------- | ---------------------------------------------------------------------- |
| Skill directory format                 | `innate-os/skills/<name>/`                                      | `metadata.json` + `episode_N.h5` + optional `*.pth` — already supported by the training pipeline. **The harness writes new episodes into this exact format.** |
| Training orchestrator client           | `ros2_ws/src/cloud/innate_training_node`                        | Submit skill → create run → download checkpoint, gated by manual approval. **The harness drives this via the existing ROS services.** |
| Cloud message types                    | `ros2_ws/src/cloud/innate_cloud_msgs`                           | Extend with three new srv/msg files (§7.4).                            |
| Cloud transfer + auth client           | `ros2_ws/src/cloud/clients`                                     | Reuse for any uploads we add (rosbags, HF artifacts).                  |
| Vision/navigation client (uninavid)    | `ros2_ws/src/cloud/innate_uninavid`                             | Pattern for the new VLM/VLA/Pose client nodes.                         |
| Brain client + primitives              | `ros2_ws/src/brain` and `innate-os/skills/*.py`                 | Where actual robot motion lives — the harness calls into these.        |
| HDF5 episode layout                    | `/action (T,A)`, `/observations/images/cam_N (T,H,W,3)`, `/observations/qpos (T,J)`, `/observations/qvel (T,J)` | Don't change. The fast-loop logger writes the same fields. |

Implication: **we are not building a new policy stack**. We're building (a) an outer loop that generates more & better episodes for the existing ACT training, and (b) a feedback loop where Claude reads results and edits skill code or hyperparameters between training runs.

---

## 3. Conceptual architecture

```
                          ~/.learning-harness  (orchestration, logs, evolution)
 ┌──────────────────────────────────────────────────────────────────────────────────┐
 │                                                                                  │
 │    ┌──────────────┐    plan.json    ┌──────────────┐                             │
 │    │ Claude       │ ───────────────►│ Trial Runner │                             │
 │    │ Planner      │                 │              │                             │
 │    │ (slow tier)  │◄─── episodes/ ──│              │                             │
 │    └──────┬───────┘   summaries     └──────┬───────┘                             │
 │           │                                │                                    │
 │   ┌───────▼────────┐                       │                                    │
 │   │ Consolidator   │                  ┌────▼─────┐                               │
 │   │ Branch manager │                  │ Episode  │                               │
 │   │ PR agent       │                  │ Store    │──► W&B / HF / B2              │
 │   └───────┬────────┘                  └──────────┘                               │
 │           │ git ops                                                              │
 │           ▼                                                                      │
 │   innate-os repo                                                                 │
 └─────────────────────────────│──────────────────────────────│─────────────────────┘
                               │                              │
                            REDIS                          REDIS
                       (pub-sub channels)             (pub-sub channels)
                               │                              │
 ┌─────────────────────────────│──────────────────────────────│─────────────────────┐
 │                             ▼                              ▼                     │
 │    ┌────────────────┐  obs.*  ┌──────────────────┐  act.*  ┌────────────────┐    │
 │    │ obs_bridge     │ ──────► │ Fast Executor    │ ──────► │ act_bridge     │    │
 │    │ (ROS → Redis)  │         │ (local LLM,      │         │ (Redis → ROS)  │    │
 │    └────────────────┘         │  10 Hz)          │         └────────────────┘    │
 │            ▲                  │  ↑ minor replan  │                  │            │
 │            │                  └──────────────────┘                  ▼            │
 │       ROS topics                       ▲                       ROS actions       │
 │     /camera /odom /joint               │                       /cmd_vel /arm     │
 │            │                           │                            │            │
 │            │       ┌──────────────────┐│                            │            │
 │            │       │ VLA / VLM / Pose ││ obs.semantic              │            │
 │            └──────►│ cloud clients    │┤────►                       │            │
 │                    │ (stubs in P1)    ││                            │            │
 │                    └──────────────────┘│                            │            │
 │                                                                                  │
 │                                ~/innate-os  (robot OS)                          │
 └──────────────────────────────────────────────────────────────────────────────────┘
```

Key invariants:

- **All orchestration and logs live in `~/.learning-harness`.** Skill code and ROS nodes live in `~/innate-os`.
- **Redis is the only contract between the two halves.** Either half can be restarted/replaced without touching the other.
- **The fast executor never calls Claude. Claude never publishes to `act.*`.** That's the whole point of the tier split.
- **Episodes are the unit of currency.** Everything — training, evaluation, evolution — operates on episode files in the existing innate-os format.

---

## 4. Loop timing & data flow

Three concentric loops, each with a different cadence:

| Loop                | Cadence          | Owner                    | What happens                                                                 |
| ------------------- | ---------------- | ------------------------ | ---------------------------------------------------------------------------- |
| Fast loop           | 10 Hz (configurable) | Fast executor (local LLM) | obs in → minor replan → action out. One Redis round-trip per tick. |
| Trial loop          | per trial (~30–120 s) | Trial Runner             | reset → run skill → detect success → save episode                            |
| Experiment loop     | per batch (~hours)    | Claude (slow planner)    | plan 50 trials → run all → consolidate → maybe edit skill → maybe retrain    |
| Evolution loop      | per generation (~days) | Consolidator + PR agent | branch lifecycle: experiment branch → evaluation → merge or discard          |

Single-trial sequence:

```
Trial Runner                            Fast Executor              Robot (via bridges)
─────────────                           ──────────────             ────────────────────
publish ctl.trial.start ─────────────►
                                        publish ctl.reset.request ─────────────►
                                                          obs_bridge mirrors /odom etc.
                                        wait obs.ready    ◄─────────── reset done
publish ctl.trial.go    ─────────────►
                                        loop @ 10 Hz:
                                          read obs.*  ◄────────────── streaming
                                          (call local LLM if drift)
                                          publish act.cmd ───────────► /cmd_vel etc.
                                        until success | timeout | failure
publish ctl.trial.stop  ─────────────►  publish ctl.trial.result
write episode_N.h5
write trial.json metadata
```

Online replan: every K ticks (default 10, i.e. 1 s) the executor compares actual obs against the skill's expected obs trajectory; if delta exceeds a threshold it asks the local LLM "given current obs and intent, what next?" and emits a one-shot override. The local LLM never owns the full plan — it only nudges.

---

## 5. Transport — Redis pub-sub & topic catalog

### 5.1 Why Redis

- Tiny dependency, available in apt, runs unprivileged.
- One process can subscribe to glob patterns (`obs.*`) — useful for the executor and the logger.
- Built-in keyspace + sorted-set primitives we'll need for the trial queue.
- JSON-encoded payloads → easy to inspect with `redis-cli monitor`.

We considered ZMQ (lower overhead, no broker) and ROS 2 (best fit for innate-os, heavy dep on harness side). Picking Redis matches your stated choice; the bridge keeps ROS interoperability.

Default endpoint: `redis://127.0.0.1:6379/0`, overridable via `HARNESS_REDIS_URL`.

### 5.2 Channel catalog (v0)

Naming: `<class>.<subject>[.<qualifier>]`. All payloads JSON.

| Channel               | Direction        | Payload schema (§8)                       | Cadence            |
| --------------------- | ---------------- | ----------------------------------------- | ------------------ |
| `obs.proprio`         | bridge → loop    | `ObservationFrame.proprio`                | 50 Hz (downsampled to 10 in loop) |
| `obs.image.cam_1`     | bridge → loop    | `ObservationFrame.image_ref` (b64 or path) | 10 Hz             |
| `obs.image.cam_2`     | bridge → loop    | same                                       | 10 Hz             |
| `obs.semantic`        | cloud → loop     | `SemanticObs` (detections, poses)          | as available (stub) |
| `obs.ready`           | bridge → loop    | `{trial_id, t_robot_ready}`                | event              |
| `act.cmd`             | loop → bridge    | `Action`                                   | 10 Hz              |
| `act.replan_hint`     | executor → bridge | `Action` (one-shot override)              | event              |
| `ctl.trial.start`     | runner → loop    | `TrialSpec`                                | event              |
| `ctl.trial.go`        | runner → loop    | `{trial_id}`                               | event              |
| `ctl.trial.stop`      | runner → loop    | `{trial_id, cause}`                        | event              |
| `ctl.trial.result`    | loop → runner    | `TrialResult`                              | event              |
| `ctl.reset.request`   | loop → bridge    | `{trial_id, pose_target}`                  | event              |
| `evt.log`             | any → logger     | `LogEntry`                                 | high               |

Patterns the executor subscribes to: `obs.*`. Logger subscribes to `obs.*`, `act.*`, `ctl.*`, `evt.*` and tees to disk.

Bytes (images, rosbag chunks) **never go through Redis as payloads**. The bridge writes them to a shared tmpfs (e.g. `/tmp/harness-shm/<trial_id>/cam_1/<ts>.jpg`) and Redis carries the path. Eliminates the broker as a bottleneck.

---

## 6. Phase 1 — `~/.learning-harness` changes

Goal of Phase 1: the entire scaffolding stands up and runs end-to-end with **stub sensors and stub robot**. Phase 2 is "now make it talk to the real robot."

```
.learning-harness/
├── planning.md                         ← this doc
├── README.md                           ← already exists
├── setup.sh                            ← already wires installer; we add `harness exp` etc.
├── bin/harness                         ← extended w/ new subcommands
├── lib/                                ← existing bootstrap (untouched)
├── control/                            ← NEW. Python package. Importable as `harness.control`.
│   ├── pyproject.toml
│   ├── harness_control/
│   │   ├── __init__.py
│   │   ├── schemas.py                  ← pydantic models (Observation, Action, Plan, Trial, …)
│   │   ├── bus.py                      ← thin redis pub/sub wrapper (json, glob subscribe)
│   │   ├── shm.py                      ← /tmp/harness-shm/ writer + reader helpers
│   │   ├── executor.py                 ← FastExecutor: 10 Hz loop, calls LocalLLM (stub)
│   │   ├── planner_claude.py           ← Slow planner: emits ExperimentPlan via Anthropic SDK
│   │   ├── planner_stub.py             ← deterministic fake planner for offline tests
│   │   ├── trial_runner.py             ← orchestrates reset → go → stop, owns trial state
│   │   ├── episode_writer.py           ← writes innate-os-compatible .h5 + metadata.json
│   │   ├── sensors_fake.py             ← canned obs publisher for stub mode
│   │   ├── robot_fake.py               ← consumes act.* and prints; for stub mode
│   │   ├── llm_local.py                ← LocalExecutorLLM ABC + OllamaClient + EchoStub
│   │   ├── llm_cloud.py                ← Anthropic client wrapper w/ prompt caching
│   │   ├── cloud_clients/
│   │   │   ├── vla_stub.py             ← returns identity action
│   │   │   ├── vlm_stub.py             ← returns empty detection list
│   │   │   └── pose_stub.py            ← returns zero pose
│   │   └── runner.py                   ← CLI entrypoint (`python -m harness_control …`)
│   └── tests/                          ← pytest, runs entirely on stubs
├── evolution/                          ← NEW. Claude-driven outer loop.
│   ├── harness_evolution/
│   │   ├── consolidate.py              ← reads episodes, scores, picks keepers
│   │   ├── propose_skill.py            ← Claude generates skill code diff
│   │   ├── branch_manager.py           ← git ops in innate-os
│   │   ├── pr_agent.py                 ← gh CLI wrapper for PRs
│   │   ├── eval.py                     ← run N-trial eval on a checkpoint
│   │   └── policies.py                 ← branch / merge / kill rules
│   └── tests/
├── logging/                            ← NEW. Episode + run logging.
│   ├── harness_logging/
│   │   ├── schema.json                 ← JSON-Schema for every log line (§8.7)
│   │   ├── writer.py                   ← jsonl writer + rotation
│   │   ├── wandb_sink.py               ← W&B run wrapper (stub if no key)
│   │   ├── hf_sink.py                  ← HF dataset push (stub if no token)
│   │   ├── rosbag_sink.py              ← upload .mcap → B2/S3/HF LFS
│   │   └── tee.py                      ← subscribe to evt.log, write to all sinks
│   └── tests/
├── agents/                             ← NEW. Templates + registry for harness-side agents.
│   ├── templates/
│   │   ├── planner_agent.py.j2
│   │   ├── evaluator_agent.py.j2
│   │   ├── consolidator_agent.py.j2
│   │   └── _manifest.yml.j2
│   ├── registry.yml                    ← list of named agents + their manifests
│   └── README.md                       ← rules (§11)
├── runs/                               ← per-experiment data dirs
│   └── <exp_id>/
│       ├── plan.json
│       ├── trials/<n>/{trial.json, frames/, replan/, log.jsonl}
│       ├── episodes/<n>.h5             ← copies promoted from innate-os/skills/<name>/
│       ├── eval.json
│       └── summary.md
├── state/
│   ├── refs.conf                       ← existing
│   ├── mounts.conf                     ← existing
│   ├── experiments.sqlite              ← NEW. Index of all runs, branches, success rates.
│   └── secrets/                        ← gitignored. wandb key, hf token, b2 creds.
└── share/                              ← existing; we'll add skills for agent creation
    └── skills/
        └── create-agent/SKILL.md       ← Claude follows this to mint a new agent
```

### 6.1 New CLI surface

Add to `bin/harness`:

```
harness loop run [--stub]                start fast executor loop (defaults to stub mode)
harness loop sensors [--stub]            start sensor publisher (fake or via bridge)
harness loop robot [--stub]              start action consumer (fake or via bridge)
harness exp plan <skill> --n 50          run Claude planner; write plan.json
harness exp run <plan.json>              execute a planned batch end-to-end
harness exp eval <run_id> --n 20         run an evaluation pass on the current best
harness exp summarize <run_id>           Claude consolidates → summary.md + proposal
harness evo branch new <skill>           create skill/<name>/exp-<ts> branch in innate-os
harness evo branch promote <branch>      open PR if eval beats baseline by threshold
harness evo branch reap                  delete stale branches per retention policy
harness log push <run_id>                push to W&B + HF + bag storage
harness agent new <type> <name>          generate agent from template
harness agent list                       list registered agents
```

### 6.2 Python dependencies (Phase 1)

Pinned in `control/pyproject.toml`:

- `redis>=5`
- `pydantic>=2`
- `numpy`, `h5py`, `Pillow`, `opencv-python-headless`
- `anthropic` (slow tier; only used when key is set)
- `httpx` (cloud client stubs)
- `wandb` (optional, lazy import)
- `huggingface_hub` (optional, lazy import)
- `gitpython` (branch manager)
- `typer` or `argparse` for CLI

Install via a project venv at `~/.learning-harness/control/.venv`, activated by `harness loop *`. No system Python pollution.

### 6.3 What's stubbed vs real in Phase 1

- **Real:** schemas, bus, shm, episode writer, trial runner, branch manager, episode log writers, W&B sink, HF sink, fake sensors, fake robot, Claude planner (uses real Anthropic API if key present), CLI.
- **Stub:** LocalExecutorLLM (echo), VLA/VLM/Pose cloud clients, rosbag uploader (writes path only, no upload).
- **Not in Phase 1 at all:** any ROS dependency, real bridge to robot, real training trigger.

You can run `harness exp run` against a stub robot end-to-end and get an `episodes/*.h5` plus an `evolution/propose_skill.py` diff written. That's the Phase 1 acceptance test.

---

## 7. Phase 2 — `~/innate-os` changes (skills / agents / cloud only)

Constraint: **we touch only `skills/`, `agents/`, and `ros2_ws/src/cloud/`.** Everything else (drivers, brain_client, urdf, launch files) stays untouched.

### 7.1 `agents/` — new entry point

```
innate-os/agents/
├── harness_agent.py                NEW. Thin wrapper that boots the harness control loop
│                                   inside the existing agent runner. ~50 lines.
├── basic_agent.py                  unchanged
├── chess_agent.py                  unchanged
└── ...
```

`harness_agent.py` does only this:

1. Reads its run config (which skill, which exp_id, dry-run or live).
2. Imports `harness_control.runner` from the harness symlink (`~/.learning-harness/innate-os/...` — wait, the harness lives outside; we add the harness `control/` path to PYTHONPATH).
3. Calls `runner.serve_executor()` which subscribes to `act.*` and emits robot commands by calling existing innate-os primitives.
4. Catches signals; on stop publishes `ctl.trial.stop`.

### 7.2 `skills/` — additive only

Add a `skills/_template/` that defines the "harness-compatible skill" contract:

```
skills/_template/
├── metadata.json                   filled with placeholders; matches existing schema
├── skill.py                        defines Skill class with .setup/.step/.success/.failure
├── reset.py                        defines reset behavior used by trial runner
├── success_criteria.py             pure-Python function: ObservationFrame -> bool
├── README.md
└── episodes/                       (created at runtime; not committed empty)
```

Existing skills (`wave`, `pick_socks`, etc.) **stay as they are**. The template is what `harness exp plan` writes for a new skill.

`Skill.step(obs)` returns either `Action` (continue) or `Plan` (the executor's local LLM may refine it). This is how "minor replan inside the skill" enters — the skill itself can return a coarse plan, and the fast loop refines it to micro-actions.

### 7.3 `ros2_ws/src/cloud/obs_bridge/` — NEW package

A new ROS 2 Python package. Its only job is to translate between ROS topics and Redis channels.

```
ros2_ws/src/cloud/obs_bridge/
├── package.xml
├── setup.py / setup.cfg
├── obs_bridge/
│   ├── __init__.py
│   ├── node.py                     main rclpy node
│   ├── obs_publishers.py           sub /joint_states, /odom, /camera/... → publish to redis
│   ├── act_subscribers.py          sub Redis act.cmd → publish /cmd_vel, call action servers
│   ├── reset_executor.py           handles ctl.reset.request via existing reset primitives
│   └── config.py                   topic ↔ channel mapping (yaml)
├── config/topic_map.yaml
└── launch/obs_bridge.launch.py
```

### 7.4 `ros2_ws/src/cloud/innate_cloud_msgs/` — additive

New message/service files:

| File                        | Purpose                                                       |
| --------------------------- | ------------------------------------------------------------- |
| `msg/SemanticObs.msg`       | VLM detections: array of `(label, bbox, conf, pose_optional)`. |
| `msg/VLATrajectory.msg`     | VLA-proposed joint or ee trajectory chunks.                    |
| `srv/StreamVision.srv`      | Start/stop a VLM stream session.                               |

Do **not** edit existing files — only add.

### 7.5 `ros2_ws/src/cloud/innate_vlm/` `innate_vla/` `innate_pose/` — NEW

Three sibling packages, all skeletons in Phase 2.0, real clients in Phase 2.x. Follow the existing `innate_uninavid` pattern (`ws_client.py` + `node.py` + `config/params.yaml`).

| Package         | What it does (when real)                                                          |
| --------------- | --------------------------------------------------------------------------------- |
| `innate_vlm`    | Stream JPEG frames to a remote endpoint (env-configurable). Republish `SemanticObs` on `~/detections`. Bridge mirrors to `obs.semantic` in Redis. |
| `innate_vla`    | Stream (RGB + lang instruction) to a remote VLA. Publish `VLATrajectory` on `~/traj`. Available to the fast executor as a high-quality "plan source". |
| `innate_pose`   | Stream RGBD to remote FoundationPose. Publish 6DoF object poses.                  |

All three accept an `endpoint_url` parameter; default endpoints are `http://localhost:0/` (stub-fail). This lets you point at private GPU instances or hosted services without touching code. Frame rate, JPEG quality, and a frame-skip ratio are all params.

### 7.6 `ros2_ws/src/cloud/innate_training_node` — additive only

Add a new service `~/submit_experiment` that takes a harness `run_id`, locates the skill dir, calls the existing `submit_skill` + `create_run` flow, and reports back. No changes to existing services.

### 7.7 What Phase 2 explicitly **does not** do

- No edits to `brain_client`, `maurice_bringup`, `maurice_msgs`, drivers, URDF, or launch files outside the new package.
- No new ROS topics on the canonical `/cmd_vel`, `/joint_states`, etc. — we read existing, we write existing.
- No replacement of `innate_training_node`'s submit flow.

---

## 8. Schemas

All payloads are JSON. Pydantic models in `control/harness_control/schemas.py` are the source of truth; `logging/schema.json` is the exported JSON-Schema used by external tooling and by Claude (so it can validate proposals).

### 8.1 ObservationFrame

```jsonc
{
  "trial_id": "exp-20260516T201030Z-0042",
  "t_robot": 12.345,              // seconds since trial.go
  "t_wall":  1715890245.123,      // unix
  "seq":     247,
  "proprio": {
    "qpos":  [/* J floats */],
    "qvel":  [/* J floats */],
    "ft":    [/* 6 floats, optional */]
  },
  "images": {                     // path-by-reference via shm
    "cam_1": "/tmp/harness-shm/exp-…/0042/cam_1/0000247.jpg",
    "cam_2": "/tmp/harness-shm/exp-…/0042/cam_2/0000247.jpg"
  },
  "semantic": null,               // SemanticObs when VLM enabled
  "extras":   {}                  // free-form: tactile, audio, battery, …
}
```

### 8.2 Action

```jsonc
{
  "trial_id": "...",
  "seq": 247,
  "kind": "joint" | "cartesian" | "twist" | "primitive",
  "vec":  [/* dim depends on kind */],
  "primitive": null,              // for kind=primitive: {"name":"arm_zero","args":{}}
  "ttl_ms": 200,                  // ignore if not consumed within ttl
  "source": "fast_llm" | "skill" | "vla" | "replan_hint"
}
```

### 8.3 Plan

```jsonc
{
  "trial_id": "...",
  "issued_t_robot": 12.0,
  "phase": "approach" | "grasp" | "lift" | "place" | "retract",
  "horizon_s": 3.0,
  "waypoints": [/* list of poses or joint targets */],
  "success_predicate": "object.lifted && ee.z > 0.4"
}
```

### 8.4 TrialSpec / TrialResult

```jsonc
// TrialSpec (Claude → runner)
{
  "trial_id":       "exp-…-0042",
  "skill":          "pick_socks",
  "skill_version":  "0a1b2c3",           // git sha of innate-os HEAD
  "conditions":     {                    // what varies between trials
    "object_pose":     [0.30, -0.10, 0.05, 0,0,0],
    "lighting":        "ambient",
    "distractors":     ["mug"]
  },
  "timeout_s":      45,
  "success_criteria_ref": "skills/pick_socks/success_criteria.py:succeeded"
}

// TrialResult (runner → store)
{
  "trial_id":       "exp-…-0042",
  "outcome":        "success" | "failure_timeout" | "failure_safety" | "failure_exception",
  "duration_s":     27.4,
  "metrics":        { "min_clearance_m": 0.12, "max_force_n": 8.4 },
  "episode_path":   "innate-os/skills/pick_socks/episodes/exp-…/0042.h5",
  "rosbag_path":    "runs/exp-…/bags/0042.mcap",
  "video_paths":    ["runs/exp-…/videos/0042_cam_1.mp4", "..."],
  "replan_count":   3,
  "judge_notes":    null                 // filled later by Claude consolidator
}
```

### 8.5 ExperimentPlan

```jsonc
{
  "exp_id":    "exp-20260516T201030Z",
  "skill":     "pick_socks",
  "baseline_skill_version": "0a1b2c3",
  "intent":    "improve recovery from initial mis-grasp",
  "trials":    [/* 50 × TrialSpec */],
  "success_threshold": 0.6,        // success rate that triggers eval pass
  "n_eval_trials":     20,
  "branch":    "skill/pick_socks/exp-20260516T201030Z",
  "claude_model": "claude-opus-4-7",
  "issued_at": "2026-05-16T20:10:30Z"
}
```

### 8.6 Episode (innate-os HDF5, unchanged)

```
/action               (T, A)    float64
/observations/qpos    (T, J)    float64
/observations/qvel    (T, J)    float64
/observations/images/cam_1   (T, H, W, 3)  uint8
/observations/images/cam_2   (T, H, W, 3)  uint8
attrs:
  trial_id, exp_id, skill, skill_version, outcome, conditions(json)
```

We append `attrs` to the existing layout — backwards-compatible with the training pipeline (which ignores unknown attrs).

### 8.7 LogEntry (JSONL, every line of every log file)

```jsonc
{
  "ts": "2026-05-16T20:11:03.421Z",
  "level": "info",                    // debug|info|warn|error
  "comp": "trial_runner",             // emitting component
  "exp_id": "exp-…",
  "trial_id": "exp-…-0042",
  "event": "trial.success",           // dotted event name (machine-grep-able)
  "data": { /* event-specific */ }
}
```

A single JSON-Schema validates this for any downstream tool, and Claude is told to validate proposals against it.

---

## 9. Evolutionary workflow & branching rules

### 9.1 Repo layout

`innate-os` repo is the canonical home of skill code and episodes. The harness does git operations against it; it never edits other files.

### 9.2 Branch naming

```
main                                      ← protected; current best skills
skill/<name>/exp-<UTC-compact>            ← experiment branch from harness
skill/<name>/exp-<UTC>/eval-<n>           ← optional sub-branch per eval pass
```

Example: `skill/pick_socks/exp-20260516T201030Z`.

### 9.3 Lifecycle

```
1. Claude proposes exp → harness creates branch off main
2. Harness writes skill edits + new episodes on the branch (commits per trial batch)
3. Submit training run via innate_training_node (manual approval gate kept)
4. New checkpoint downloaded → commit on same branch
5. harness exp eval runs 20 fresh trials → eval.json
6. If eval beats main by THRESHOLD (default +10pp success, ≥ baseline n_eval) → open PR
7. PR description = consolidator's summary.md
8. Human review + merge — or close + branch is reaped after RETENTION days
```

### 9.4 Commit & PR rules

Every commit on an experiment branch must include in its message:

```
[exp:<exp_id> trial:<n>] <subject>

success_rate: 0.62 (50 trials)
baseline:     0.51 (skill/pick_socks/main)
delta:        +11pp
artifacts:
  episodes:   12 new
  checkpoint: act_policy_step_135000.pth
```

PR title format: `[skill:<name>] <exp_id> +Δpp (n=<eval>)`.

The PR agent attaches:
- `summary.md` (consolidator output)
- Link to W&B run
- Link to HF dataset version
- List of `dropped/` episodes (with reasons)

### 9.5 Reaping

`harness evo branch reap` removes branches that:
- have not been touched in `HARNESS_BRANCH_RETENTION_DAYS` (default 14), **and**
- are not the parent of an open PR, **and**
- have no manual `keep` tag.

Run this from a daily cron (suggested) — not auto, but a single command.

### 9.6 Who decides what

| Decision                                   | Agent                | Where it runs        |
| ------------------------------------------ | -------------------- | -------------------- |
| What 50 trials to run                      | Claude (planner)     | host machine         |
| Trial outcome (success vs failure)         | Skill's success_criteria.py (deterministic); Claude (judge) for ambiguous | host (post-trial)    |
| Tick-level action                          | Local LLM (fast)     | Jetson               |
| Edit skill code                            | Claude (consolidator)| host                 |
| Open a PR                                  | PR agent             | host                 |
| Merge a PR                                 | **Human**            | GitHub UI            |
| Create a new agent type                    | Claude + template    | host (via §11)       |

We can later promote some decisions (e.g. auto-merge if delta is large and tests pass), but **manual merge is the Phase 1 default.**

---

## 10. External publishing (W&B / HF / rosbag storage)

### 10.1 Weights & Biases

- One W&B run per **experiment batch** (50 trials).
- Project: `innate-evolution`, run name: `<skill>/<exp_id>`.
- Logged per trial: outcome, duration_s, replan_count, metrics from TrialResult, link to video.
- Logged once per run: success_rate, plan.json, consolidator summary, baseline diff, checkpoint id.
- Optional: a W&B Table of episodes with video columns (cap at 1 GiB per run).
- Key: `~/.learning-harness/state/secrets/wandb.txt`. Lazy import; if absent, `wandb_sink` becomes a no-op.

### 10.2 Hugging Face

Two artifacts per consolidated skill version:

- **Dataset:** `innate-inc/skill-<name>` — versioned. New revision per `exp_id` that passes consolidation. Contains: `episodes/*.h5`, `metadata.json`, `trial_results.parquet`, `success.json`.
- **Model:** `innate-inc/skill-<name>-act` — new revision per training run that downloads a checkpoint. Contains: `act_policy_step_*.pth`, `dataset_stats.pt`, `metadata.json`.

Push only when:
- consolidator marks the run "publishable" (success_rate ≥ threshold), and
- a human-set `HARNESS_HF_PUSH=1` env flag is true (safety against accidental publish).

### 10.3 Rosbags

- One `.mcap` per trial, recorded by the bridge alongside the .h5.
- Upload destination is configurable: B2 / S3 / HF LFS (default: B2 if creds present; otherwise local archive).
- Push happens asynchronously after the trial; the trial's `TrialResult.rosbag_path` records the eventual URL (or local path if upload is deferred / disabled).
- Size budget: per-trial bag capped at 500 MiB (configurable). Cameras may downsample to 5 Hz in the bag (separate from the 10 Hz obs stream).

### 10.4 Index

`state/experiments.sqlite` is the local ledger: one row per trial with columns `(exp_id, trial_id, skill, version, outcome, duration_s, episode_path, rosbag_url, wandb_url)`. Drives `harness exp list`, `harness exp show`, and the consolidator.

---

## 11. Agent creation standard

How Claude makes a new agent for the harness.

### 11.1 Agent manifest (yaml)

```yaml
# ~/.learning-harness/agents/<name>/manifest.yml
name: pick-socks-evaluator
type: evaluator                       # planner|executor|consolidator|evaluator|custom
version: 0.1.0
description: "Run 20 evaluation trials and score the result."
inputs:
  - { name: exp_id,  type: string,  required: true }
  - { name: n,       type: int,     default: 20    }
outputs:
  - { name: success_rate, type: float }
  - { name: report,       type: path  }
required_services:
  - redis
  - innate-os/skills/pick_socks
required_tools:
  - harness loop
  - harness exp eval
model:
  primary:  claude-opus-4-7
  fallback: claude-sonnet-4-6
  reason:   "judging ambiguous failures wants the big model"
budget:
  max_tokens: 200000
  max_minutes: 30
```

### 11.2 Code template

`agents/templates/<type>.py.j2` (Jinja2). Claude fills the placeholders by reading the manifest. Must conform to one of the four type interfaces in `harness_control.agents`.

### 11.3 Registration

Append the agent dir to `agents/registry.yml`. `harness agent list` reads this file; nothing is loaded at import time.

### 11.4 The "create agent" skill

`share/skills/create-agent/SKILL.md` is a SKILL.md that walks Claude through:

1. Ask the user the agent type + name (or take from CLI args).
2. Generate `manifest.yml` from `_manifest.yml.j2`.
3. Generate code from `<type>.py.j2`.
4. Write tests/smoke test.
5. Append to registry.
6. Open a PR in the harness repo.

This is the only standardized path. **No agent is added by hand-written code outside this skill** — keeps the contract enforceable.

---

## 12. Cloud refactor — VLM / VLA / FoundationPose

### 12.1 Why this fits in `ros2_ws/src/cloud/`

That directory already hosts cloud-leaning nodes (`innate_uninavid` for cloud nav, `innate_training_node` for training orchestration). Adding `innate_vlm`, `innate_vla`, `innate_pose` keeps cloud concerns in one place.

### 12.2 Pattern (all three nodes)

```
On startup: connect to endpoint_url (WS or gRPC), send session_init with skill metadata.
Loop:
  if frame_due:
    grab latest /camera frame
    jpeg-compress + downsize to (W, H) per param
    send frame (binary) + optional lang prompt
  on response:
    parse → publish typed message
    bridge mirrors to redis obs.semantic / obs.vla / obs.pose
```

### 12.3 Endpoint policy

- **No baked-in URLs.** All endpoints are env vars or ROS params, default `disabled`.
- Three deploy modes per node, env-selectable:
  - `disabled` — node runs, publishes nothing. Fast loop sees no semantic obs.
  - `stub` — node returns canned data (useful for dev).
  - `live` — connects to configured endpoint.
- Auth via the existing `clients/` (innate service key).

### 12.4 Latency budget

- VLM @ 5 Hz @ 224×224 JPEG ≈ 50 KB/frame ≈ 250 KB/s. Easily fits over Tailscale.
- VLA may be batched (chunk-of-actions every 1 s); not in the 10 Hz loop's critical path.
- FoundationPose @ 5 Hz @ RGBD; ≈ 1 MB/s on Jetson upload — viable.

If/when we self-host: GPU instance behind Tailscale, same client unchanged. We do **not** put model weights on the Jetson except for the fast executor LLM.

### 12.5 Fast executor's use of cloud signals

The fast executor subscribes to `obs.semantic`, `obs.pose`, and `obs.vla` patterns. Defaults: ignore them. A skill that wants them sets `uses: [vlm, pose]` in its metadata; the executor then includes them in the LLM prompt context.

---

## 13. Open decisions for you to confirm

These shape the build; I'll wait on these before writing code.

1. **Local LLM choice for the fast executor.** Top candidates on Orin: `Qwen2.5-3B-Instruct` (good w/ tool-calling), `Llama-3.2-3B`, or a small VLA when ready. Default plan: **Ollama as the runtime** (`HARNESS_OLLAMA_URL=http://127.0.0.1:11434`), model id in env. Confirm Ollama or pick a different runtime (TGI, vLLM, llama.cpp, MLC).
2. **Redis vs ZMQ.** I went with **Redis** per your message. If you'd rather skip a broker, ZMQ XPUB/XSUB is straightforward — but the logger benefits a lot from Redis pattern subscribe and keyspace TTLs.
3. **Where does Claude run.** Default: **host (this machine, claude CLI)**. The harness calls `claude` non-interactively for planner/consolidator. Alternative: Anthropic SDK with prompt caching — more cost-efficient but loses CLI's session memory and skills. I lean toward calling the SDK from Python for planner (deterministic, cached); CLI for any free-form consolidation work.
4. **Initial fast-loop rate.** I have 10 Hz / 1 Hz as defaults, all configurable. Confirm or change.
5. **`obs_bridge` package location.** I put it in `ros2_ws/src/cloud/obs_bridge/`. Cloud feels like the wrong neighborhood (the bridge is local). The right slot is probably `ros2_ws/src/maurice_bot/` — but you said no edits outside `cloud/`. Confirm I should keep it in `cloud/`, or relax that constraint for **just this one package**.
6. **PR auto-open threshold.** Default proposed: +10 percentage points success rate over baseline AND n_eval ≥ 20. Tunable in `evolution/policies.py`. Confirm or pick numbers.
7. **HF repo namespace.** Default `innate-inc/skill-<name>`. Confirm org name + visibility (private vs public datasets/models).
8. **Rosbag storage.** Default proposed: Backblaze B2 if creds present, fallback local archive. Acceptable, or do you want HF LFS / S3 by default?
9. **Reset is a skill or a primitive?** I'm assuming each skill defines its own `reset.py`. Alternative: a shared `skills/_reset/` that handles arm-home + scene-reset. The Claude planner needs to know which exists when generating reset commands.
10. **Manual approval gate.** `innate_training_node` already gates training runs on approval. Should the harness's "promote to PR" similarly gate, or only the human-merge step? My recommendation: keep training approval as-is; harness auto-opens PRs but never auto-merges.

---

## 14. Implementation milestones (superseded — see §22 for the multi-stage build plan)

The original M1–M14 listing remains here for context; §22 reorganizes them into nine build stages (A–I) that include the peer-bot, voice, self-fine-tune, and cord-untangle work added later.

### Phase 1 — harness only (everything in `~/.learning-harness/`)

1. **M1 — Schemas + bus.** `control/` package skeleton; pydantic models; redis bus wrapper; shm helper; passing pytest for round-tripping. *Accept: `python -m harness_control.bus_smoke` does pub/sub with images by-reference.*
2. **M2 — Fake trial loop.** Trial runner, fake sensors, fake robot, episode writer that produces a valid innate-os .h5. *Accept: `harness loop run --stub` produces a real episode_0.h5 readable by h5py with all expected fields.*
3. **M3 — Logging tee.** Logger subscribes to `evt.*`, writes jsonl, W&B + HF + rosbag sinks (W&B/HF as no-ops without keys). *Accept: a fake trial leaves a clean `runs/<exp_id>/` tree with passing JSON-Schema validation.*
4. **M4 — Claude planner + stub executor LLM.** Planner emits valid ExperimentPlan; runner consumes it; executor calls LocalExecutorLLM (echo stub). *Accept: `harness exp plan pick_socks --n 5` → `harness exp run plan.json` completes 5 fake trials end-to-end.*
5. **M5 — Consolidator + branch manager (dry-run).** Reads run outputs, scores them, calls Claude, writes a proposed `summary.md` and a unified diff against the skill dir. Branch manager creates a branch and applies the diff (still in dry-run mode). *Accept: a synthetic exp generates a real branch in a scratch innate-os clone.*
6. **M6 — Eval + PR agent.** `harness exp eval` runs N trials on a branch's checkpoint; PR agent compares to baseline and opens (or doesn't) a PR. *Accept: fake-pass branch yields PR with the right title/body; fake-fail branch yields no PR.*
7. **M7 — Agent template skill.** `share/skills/create-agent/SKILL.md` + templates; `harness agent new evaluator some-name` produces a valid agent dir. *Accept: a newly minted evaluator agent can be run by the registry.*

Phase 1 exit criterion: **`harness exp run` works end-to-end on stubs**, producing episodes, logs, a branch, and (optionally) a PR.

### Phase 2 — innate-os wiring (touches only skills / agents / cloud)

8. **M8 — `obs_bridge` package.** Subscribe to existing canonical topics, publish to Redis; subscribe to `act.cmd`, publish `/cmd_vel`. *Accept: with the Jetson booted, `redis-cli psubscribe 'obs.*'` shows live joint state.*
9. **M9 — `harness_agent.py` in innate-os.** Boots the harness executor inside the existing agent runner. *Accept: with bridge + harness_agent both running, a stub trial actually moves the robot to home.*
10. **M10 — Cloud msg additions.** `SemanticObs`, `VLATrajectory`, `StreamVision.srv` — added, no edits to existing files. *Accept: ROS build clean; bridge can subscribe to a stub publisher of each.*
11. **M11 — `innate_vlm` / `innate_vla` / `innate_pose` skeletons.** Three packages in `stub` mode. *Accept: each launches, emits canned messages at configured rate.*
12. **M12 — `submit_experiment` srv on training node.** Add new service to the existing training node; harness can call it; existing services unchanged. *Accept: `harness exp submit <run_id>` triggers a training run on the orchestrator.*
13. **M13 — Real fast-LLM executor.** Wire Ollama (or chosen runtime) into `llm_local.py`. *Accept: under the real robot, executor produces actions at ≥ 8 Hz steady-state.*
14. **M14 — First real evolution loop.** Pick one existing skill (probably `wave` as the safest), run a 50-trial batch, consolidate, evaluate, PR. *Accept: a merged PR with measurable success-rate delta.*

Once M14 lands, the system is doing exactly what you described.

---

## 15. Risks & how this plan addresses them

| Risk                                                                | Mitigation                                                                                  |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Robot does unsafe action because fast LLM hallucinates              | `Action.ttl_ms` + bridge ignores stale/unsafe commands; primitive safety bounds untouched.   |
| Episode log diverges from training pipeline expectations            | We write the existing format (HDF5 with the same keys); added attrs only; covered by tests. |
| Claude rewrites a skill in a way that breaks downstream nodes       | Skill edits land on a branch and go through manual PR; no auto-merge.                       |
| Cloud VLM/VLA latency spikes wreck the fast loop                    | Fast loop never blocks on cloud topics; they are optional inputs with TTL.                  |
| Redis becomes a bottleneck or single point of failure               | Payloads are tiny (no images on the wire); local instance; bridge tolerates broker restart. |
| Branches accumulate / GH gets noisy                                 | `harness evo branch reap` + retention policy; PRs only when threshold met.                  |
| Secrets land in git                                                 | All secrets in `state/secrets/` which is gitignored at harness root; `git ls-files` smoke test on every push. |
| Disk fills with rosbags                                             | Per-trial cap; uploader-or-archive; pruner command for old `runs/<exp_id>/`.                |

---

---

## 16. Bot-to-bot peer learning (multi-agent)

Two Maurice bots take turns: one **worker** acts, one **watcher** observes and narrates. They are physically co-located, audibly communicate, and share data digitally. The harness facilitates turn-taking and frame calibration. Either bot can be either role.

### 16.1 Bot identity

Per-bot env, set in `~/.learning-harness/state/identity.env`:

```sh
HARNESS_BOT_ID=maurice-01            # unique per Jetson
HARNESS_BOT_DISPLAY_NAME="Maurice"   # what TTS calls itself
HARNESS_PEER_BOT_IDS=maurice-02      # comma-separated
```

Every swarm message carries `src` and `dst` (or `*`). All `obs.*` / `act.*` / `ctl.*` channels are still local to each bot. A new `swarm.*` family crosses bots.

### 16.2 Swarm bus (cross-bot transport)

Local bus stays Redis-on-Jetson. Cross-bot bus is **MQTT** running on one bot (or a third box) accessible over Tailscale (already in your openclaw config). Why MQTT not Redis-over-Tailscale:

- Designed for unreliable-network multi-subscriber pubsub.
- QoS levels (1 = at-least-once) for important events.
- Last-will message so a dropped bot is detectable.
- Auth via mTLS or username/password — fits the Innate service-key pattern.

A small `swarm_bridge.py` daemon per bot mirrors selected local channels into MQTT and vice versa:

| Local Redis pattern | ↔ | MQTT topic                                  |
| ------------------- | - | ------------------------------------------- |
| `swarm.role.*`      |   | `bots/<src>/role/*`                         |
| `swarm.turn.*`      |   | `bots/<src>/turn/*`                         |
| `swarm.narration.*` |   | `bots/<src>/narration/*`                    |
| `swarm.user.*`      |   | `swarm/user/*`                              |
| `obs.image.cam_1` (mirrored only when worker) | | `bots/<src>/preview/cam_1` (1 Hz, downsized) |
| `obs.proprio` (mirrored only when worker) |   | `bots/<src>/proprio` (5 Hz)                 |

Bandwidth: full image stream stays local; the swarm bus only sees low-rate previews. High-fidelity exchange goes through HF dataset push (§16.6), not the live wire.

### 16.3 Role state machine

Each bot runs a `role_agent.py` (new, in `innate-os/agents/`) that holds the role state:

```
                 ┌──────────┐
   boot ────────►│   IDLE   │
                 └────┬─────┘
              swarm.role.request{role=worker}
                      ▼
                 ┌──────────┐    peer ack
                 │ NEGOTIATE│◄────────────
                 └────┬─────┘
                      ▼
                ┌───────────┐ ctl.trial.go    ┌──────────┐
                │  WORKER   │────────────────►│ EXECUTING│
                └───────────┘                 └────┬─────┘
                      ▲                            │ trial.stop
                      │  swarm.turn.done           ▼
                      └───────── ┌──────────┐ ◄────┘
                                 │  IDLE    │
                                 └──────────┘
                ┌───────────┐
                │  WATCHER  │  (mirror state machine; sees worker's previews + own cams)
                └───────────┘
```

Default policy: alternate after every N trials (N=10 by default). On `swarm.role.request{role=watcher}` from peer, current worker yields after the current trial completes — never mid-trial. Override possible via `swarm.user.directive`.

### 16.4 Narration agent (watcher side)

When a bot is **watcher**, a new agent `watcher_agent.py` runs in `innate-os/agents/`:

1. Receives peer's `bots/<peer>/preview/*` and `bots/<peer>/proprio` from MQTT (plus its own cameras pointed at peer).
2. Maintains an estimate of peer's end-effector pose **in shared world frame** (§16.5).
3. Runs a small VLM (local or remote) on its own camera every 1 s → "object detected at (x, y, z)".
4. Computes diagnostic deltas: gap-to-target, joint-near-limit, base drift, cord-wrap status.
5. Emits two streams:
   - **`swarm.narration.text`** — natural-language one-liners. Example: *"Maurice, your gripper is five centimeters to the left of the sock. Lower by three."*
   - **`swarm.narration.numeric`** — structured. Example:
     ```json
     {"src":"maurice-02","ts":1715890245.1,"corrections":{
        "ee_translation_m":[0.05,0.0,-0.03],
        "joint_deltas_rad":{"j5":-0.12},
        "warnings":["cord_wrap_540deg","near_joint_limit:j2"]}}
     ```
6. Text goes to local TTS (§18.2) so the worker physically hears it. Numeric goes to worker's `obs.semantic` channel and is included in the next fast-loop prompt.

### 16.5 Frame calibration ("they are the same")

Two bots, two world frames. We need a **shared reference frame** so coordinates are mutually intelligible.

**Calibration ceremony** at session start, run once per (location, day) by `harness swarm calibrate`:

1. Place an AprilTag fiducial in view of both bots (or use a tag on each bot's base).
2. Each bot detects the fiducial → `T_base_tag^bot`.
3. Solve for `T_bot01_bot02 = T_bot01_tag · T_tag_bot02^-1`.
4. Persist to `state/calibration.yaml` with timestamp.

Refresh: re-run if either bot moves base > 5 cm or > 5° since last ceremony, or every 8 h. Stale > 24 h → narration is downgraded to "approximate" mode.

All narration uses **world frame**. Each bot converts to its own base frame before commanding.

### 16.6 Cross-bot data sharing

Two channels:

- **Live preview (low fidelity).** MQTT preview topic at 1 Hz, JPEG ≤ 50 KB. Enough for narration; not enough for training.
- **Post-trial publish (high fidelity).** After each trial, the worker pushes the episode .h5 and the rosbag to the HF dataset for this skill. The watcher's role_agent watches for `dataset_revision` events from HF and pulls down the latest. Net: each bot can replay any trial the other has done.

The watcher can also "see itself" by pulling its own peer's preview while it's the worker. The HF push is what lets either bot review past trials offline.

### 16.7 Shared-skill propagation

When a skill on bot-01 is promoted (PR merged on `main`), bot-02 picks it up by:

1. Watching HF model repo for new revision (or git poll on innate-os/main).
2. Running an eval pass on its own hardware (small N, default 10 trials).
3. If its eval matches bot-01's claim within ±5pp, accepts the skill and continues.
4. If it diverges, opens an issue tagged `peer-divergence` with the eval gap. Skill is **not auto-rolled-back** — humans decide. This catches "the new skill only works on bot-01's specific kinematics."

---

## 17. Self-fine-tuning the fast executor

Yes — the orchestrator LLM can fine-tune itself on its own good episodes. It's a small LoRA adapter trained off-Jetson, hot-swapped in.

### 17.1 Why this is feasible

- Fast executor is a 3B-class model; LoRA adapters are ~50 MB.
- Each trial produces ~300 `(obs, decision)` traces at 10 Hz over 30 s.
- 50 trials × ~50% success rate ≈ 7500 positive (state→action) samples per experiment — plenty for a LoRA pass.
- Training off-Jetson is cheap (consumer GPU); hot-swap is one Ollama `cp` + restart.

### 17.2 Data flow

```
1. Episode runs. Executor logs each tick:
   (prompt_excerpt, plan_snapshot, action_emitted, was_replan_hint?) → traces/<trial>.jsonl
2. After trial: trial outcome attached → labeled.jsonl
3. After consolidation: keepers list → train/<exp_id>.jsonl
4. Builder converts to one of two formats:
   • SFT: (prompt → gold_action) from successful keepers only
   • DPO: (prompt → success_action, failure_action) from paired traces
5. Upload to training orchestrator → LoRA fine-tune of base model
6. Resulting adapter file → HF model repo (innate-inc/orchestrator-<bot>-lora)
7. Jetson pulls adapter, Ollama Modelfile updated:
       FROM qwen2.5:3b
       ADAPTER ./exp-<id>.gguf
8. Hot-swap: `ollama create orch-v<n> -f Modelfile`
9. A/B promotion (§17.4) decides whether to use it.
```

### 17.3 New components

| New file                                                | Where               | What                                                              |
| ------------------------------------------------------- | ------------------- | ----------------------------------------------------------------- |
| `control/harness_control/sft_builder.py`                | harness             | Converts trace + outcome → SFT/DPO jsonl                          |
| `control/harness_control/adapter_swap.py`               | harness             | Talks to local Ollama: build, list, swap, gc                      |
| `evolution/harness_evolution/lora_promote.py`           | harness             | A/B promotion loop (§17.4)                                        |
| `ros2_ws/src/cloud/innate_training_node/finetune.py`    | innate-os (additive)| New mode "lora-orchestrator" for the existing service             |
| `innate-os/skills/_template/uses_orchestrator.json`     | innate-os           | Skill flag: does this skill use the orchestrator LLM at all       |

### 17.4 A/B promotion

A new adapter is **never** promoted automatically. After build:

1. Mark it `candidate-v<n>`.
2. Run 20 eval trials, model A (current prod) vs model B (candidate) interleaved.
3. Compute success-rate delta + win-rate per trial.
4. Promote if `delta ≥ +5pp` and `n ≥ 20` and `lower_ci_95 > 0`. Else discard.
5. Always keep last 3 versions on disk for instant rollback (`adapter_swap.py rollback`).

### 17.5 Risks specific to self-FT

- **Reward hacking** — the executor learns to *appear* successful by emitting actions that satisfy our success criteria but aren't useful. Mitigation: success criteria includes both robot state AND scene state (which the executor doesn't directly control); watcher-validated success required for keepers.
- **Catastrophic forgetting on other skills.** Mitigation: per-skill adapters (Modelfile per skill), or a small replay buffer of mixed-skill data in every fine-tune.
- **Distribution shift after enough self-FT iterations.** Mitigation: every Nth iteration includes some demonstrations from base (human teleop or original ACT rollouts).

---

## 18. Voice + always-on Claude user feedback

The bot speaks. The bot listens. A long-lived Claude process always has the floor and can intercept anything.

### 18.1 Voice stack

Per bot, one `voice_agent.py` (new, `innate-os/agents/`):

| Direction | Component | Default                                              |
| --------- | --------- | ---------------------------------------------------- |
| out (TTS) | Piper or Coqui XTTS (local, GPU-light)               | `piper` model `en_US-amy-medium` (~60 MB, real-time on Orin) |
| in (STT)  | Whisper.cpp (`base.en` or `small.en`)                | `base.en` (~140 MB, near-real-time)                  |

Audio buses (local Redis):

| Channel              | Direction        | Payload                                                        |
| -------------------- | ---------------- | -------------------------------------------------------------- |
| `voice.say`          | any → voice_agent | `{text, voice?, urgency: "low"|"normal"|"interrupt"}`         |
| `voice.heard`        | voice_agent → any | `{text, ts, lang, vad_conf, src_bot_or_user}`                  |
| `voice.muted`        | controller       | bool toggle (e.g. while listening for narration)               |

Push-to-talk: hardware button on Maurice can publish `voice.listen.start` / `voice.listen.stop` to bound the STT context window.

### 18.2 "Out loud" = real audio, not network

Narration from the watcher is **spoken** — not just JSON over MQTT. The worker hears the watcher with its mic, then `voice_agent` posts to `voice.heard` for downstream consumption. This gives the user a window into the loop: they hear it too.

To avoid runaway feedback loops (worker repeats what watcher just said), the speaker injects an inaudible marker (or simply: voice_agent filters its own TTS output via timestamp suppression).

### 18.3 Always-on Claude (user-feedback daemon)

A long-running Claude process per bot subscribes to `voice.heard` and is the *only* thing that can write to `evt.user_directive`:

```
voice.heard   ─────►  filter (is this addressed to me? wake word / user voice)
                                │
                                ▼
                       Claude session (kept warm, prompt-cached)
                                │
                                ▼
                       evt.user_directive  {kind, target, params}
                                │
                                ▼
                       Trial Runner / Planner consumes
```

Daemon implementation: `agents/feedback_daemon.py`, talks to Claude via the Anthropic SDK with **prompt caching** so the long system prompt (rules, current exp_id, skill manifest) stays warm. Cheap model tier (Haiku) for triage; escalates to Opus for plan edits.

Cost guard: per-day token cap (`HARNESS_FEEDBACK_DAILY_TOKENS`, default 1M). When exceeded, daemon downgrades to pattern-match-only mode.

User directive kinds:

```jsonc
{ "kind": "pause_trial",  "target": "current" }
{ "kind": "edit_plan",    "target": "exp-…", "patch": {"trials":[{"add":{...}}]} }
{ "kind": "say",          "target": "peer-bot", "text": "stop, you're hitting the cord" }
{ "kind": "promote",      "target": "exp-…",  "to": "main", "ack": "human" }
{ "kind": "freeze_skill", "target": "pick_socks", "reason": "regression observed" }
```

The directive itself is logged and visible in the next consolidator pass — Claude knows what the user said and can use it as judgment ground truth.

### 18.4 Wake-word & disambiguation

Default wake-word: the bot's display name ("Maurice"). The user can say "Maurice, …" to address bot-01; "Hey both, …" addresses both. The daemon also accepts text via `~/.learning-harness/ipc/feedback/inbox/*.txt` (§19).

---

## 19. File-IPC for codex / claude / harness coordination

Per your direction: codex and the claude CLI talk via files. The harness uses the same convention so anything (cron, a remote shell, a notebook) can drop a message.

### 19.1 Layout

```
~/.learning-harness/ipc/
├── feedback/
│   ├── inbox/                # user → feedback_daemon
│   └── archive/
├── claude/
│   ├── inbox/                # any → claude (CLI sessions tail this)
│   ├── outbox/               # claude → any
│   └── archive/
├── codex/
│   ├── inbox/                # claude (or harness) → codex for execution
│   ├── outbox/               # codex's results
│   └── archive/
├── harness/
│   ├── inbox/                # any → harness CLI runner
│   └── archive/
└── README.md
```

### 19.2 Message format

One JSON file per message. Maildir-style atomic write (`<ulid>.tmp` → rename to `<ulid>.json`). Consumer renames to `.processing`, then to `.done` or `.failed`. No locks. ULID gives ordering.

```jsonc
{
  "id": "01JC...",
  "from": "feedback_daemon",
  "to":   "codex",
  "kind": "execute",
  "ts":   "2026-05-16T20:30:11Z",
  "body": {
    "task": "open a PR with the consolidator diff at runs/exp-…/proposal.diff",
    "context_files": ["runs/exp-…/proposal.diff", "runs/exp-…/summary.md"],
    "reply_to": "claude"
  }
}
```

### 19.3 Which agent does what

| Agent       | Reads inbox              | Writes outbox to     | Typical job                                 |
| ----------- | ------------------------ | -------------------- | ------------------------------------------- |
| claude CLI  | `claude/inbox/`          | `codex/inbox/` or `harness/inbox/` | consolidate, propose, plan-edit  |
| codex CLI   | `codex/inbox/`           | `claude/inbox/`      | run commands, write skill code, run tests   |
| harness     | `harness/inbox/`         | any                  | structured operations (sync, eval, push)    |
| feedback_d. | `feedback/inbox/` + voice | `claude/inbox/`     | enqueue user directive for claude review    |

A simple `harness ipc tail` shows the live stream of messages across all dirs.

### 19.4 Why files over a service

- Survives daemon restarts; nothing is lost.
- Trivially auditable (`ls ipc/*/archive/ | wc -l`).
- A human can manually drop a file to inject input.
- No protocol versioning across processes — just JSON.

---

## 20. Anatomy-aware live-sweep & cord awareness

Replaces "solve offline IK for each waypoint" with "stream, try, retreat-if-unsafe." Encourages exploration *bounded* by a fast safety check.

### 20.1 Safety envelope

`harness_control/safety_envelope.py`:

```python
def check(qpos, qvel, world, intended_delta) -> Verdict:
    # Hard joint stops (URDF)
    # Soft joint stops (margin from hard)
    # Self-collision via capsule SDF over forward-kinematics
    # Ground plane collision (EE z >= z_floor)
    # Workspace ceiling / table edges (configurable)
    # Cord wrap > threshold
    # Returns: ok | warn | abort, with reason and a recovery_delta
```

Called by the fast executor every tick **before** publishing `act.cmd`. If `abort`, the executor emits a `safety_retreat` action that moves toward last-safe pose; if `warn`, scales the commanded velocity down.

URDF + capsules pre-baked into `state/anatomy_<bot>.pkl` on first boot; refreshed when URDF changes.

### 20.2 Exploration mode

Fast executor has two operating modes:

| Mode        | Behavior                                                                              |
| ----------- | ------------------------------------------------------------------------------------- |
| `disciplined` | Only emit actions inside skill's intended plan envelope. Default for `learned` skills. |
| `exploratory` | Allow LLM to propose deltas outside the plan, subject to safety envelope.            |

`exploratory` is opt-in per skill manifest. Used heavily during the data-collection phase (early exp) to widen the dataset; tightened later.

### 20.3 Cord-state estimator

Cords matter because Maurice is plugged in and a wrapping cord pulls or pinches.

`harness_control/cord_state.py`:

```python
@dataclass
class CordState:
    wrap_rad:   float       # signed cumulative base yaw since last "untangled"
    last_reset: float       # ts
    confidence: float       # decays as time since calibration grows
```

Estimator integrates base yaw (from `/odom` or wheel encoders) and tracks `wrap_rad`. Two thresholds, configurable in `state/cord_policy.yaml`:

- `wrap_warn_rad`  default `4π` (720°) — emits `evt.cord_warning`, narration urgency rises.
- `wrap_abort_rad` default `6π` (1080°) — safety envelope returns `abort`; fast loop forces a retreat.

Reset events:

- Explicit user directive (`{"kind":"cord_reset"}`).
- VLM-confirmed untangle (§20.5).
- Manual button on Maurice.

### 20.4 Live-sweep skill primitive

A new shared primitive in `innate-os/skills/_primitives/live_sweep.py` (additive — primitives live in `skills/`):

```python
def live_sweep(joint, direction, max_rad, step_rad=0.02, hz=20, on_event=None):
    """
    Stream small deltas on `joint` in `direction` until one of:
      • cumulative motion reaches max_rad
      • safety_envelope returns abort
      • on_event(obs) returns True
    No offline IK. Pure forward dribble with online abort.
    """
```

Used by:
- Initial skill exploration ("sweep j5 until you see the object move").
- Untangle skill (§20.5).
- Calibration ("sweep until end-effector visible to camera_2").

### 20.5 `untangle_from_cord` skill (peer-required)

This is the **integration test** for the peer-learning stack. The worker cannot see its own cord wrap; the watcher must guide.

Skill protocol:

1. Worker enters `untangle` mode → publishes `swarm.role.request{role=worker, skill="untangle_from_cord"}`.
2. Watcher accepts → positions self for back/base view (`live_sweep` on its base + arm until visible).
3. Watcher's VLM-aware analyzer estimates cord topology and direction of wrap:
   ```json
   {"wrap_dir":"ccw","est_wraps":2.4,"recommend":{"axis":"base_yaw","rad":-1.7}}
   ```
4. Watcher publishes correction on `swarm.narration.numeric` AND speaks via TTS: *"Maurice, rotate counterclockwise about 100 degrees."*
5. Worker's executor receives, applies as `live_sweep("base_yaw", -1, max_rad=2.0, on_event=watcher_confirms_untangled)`.
6. Worker streams motion. Watcher's analyzer publishes `swarm.cord.status` at 2 Hz.
7. When `est_wraps < 0.2` → watcher publishes `swarm.cord.untangled` + speaks *"You're clear."*
8. Worker stops, publishes `evt.cord_reset` → cord state estimator zeros out.
9. Both bots return to IDLE; trial result logged.

This skill is the first one we will ship end-to-end on the multi-stage plan (Stage H).

### 20.6 Skill anatomy template

New `innate-os/skills/_template/` adds these files (in addition to the basic ones in §7.2):

| File                       | Purpose                                                  |
| -------------------------- | -------------------------------------------------------- |
| `kinematics.yaml`          | Per-skill envelope overrides (tighter limits, no-go zones) |
| `requires.yaml`            | Required peer role: `solo` / `worker_only` / `worker+watcher` |
| `cord_policy.yaml`         | Per-skill cord thresholds (e.g., untangle skill ignores warn) |
| `narration_template.md`    | Prompt fragment the watcher LLM uses to phrase corrections |

---

## 21. Updated risks & mitigations (peer-bot, voice, self-FT, cord)

| Risk                                                              | Mitigation                                                                                          |
| ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Bots collide                                                      | Watcher monitors EE distance to peer's volume; abort threshold (~30 cm); shared safety envelope.    |
| Audio feedback loop                                               | Suppress own TTS in own STT for `len(text) * 0.7 s` after emit; speakers physically aimed apart.     |
| Watcher narration arrives too late to matter                      | Narration tagged with worker `seq`; worker only applies if `now - emit_seq < ttl_seqs` (default 10).|
| Self-FT regresses other skills                                    | Per-skill LoRA + small replay buffer of base demos; A/B with rollback (§17.4).                       |
| Reward hacking in self-FT                                         | Success criteria must include world-state checks the executor doesn't control; watcher-validated.    |
| Cord estimator drift                                              | Hard cap on wraps; VLM watcher cross-checks at every untangle event; estimator confidence decays.    |
| Frame calibration stale → bad coordinates                         | Re-cal every 8 h or > 5 cm base motion; narration degrades to "approximate" when stale.              |
| MQTT broker unavailable                                           | Bots fall back to solo mode (skip swarm features); local trials continue.                            |
| Always-on Claude token cost                                       | Haiku triage, Opus only on escalation, per-day token cap, prompt caching enabled.                    |
| File-IPC race / orphan files                                      | Maildir convention (tmp → final rename, processing → done); janitor every hour removes >7-day `.done`.|
| HF push pushes secrets                                            | `git ls-files` smoke-check on every push; pre-push hook scans for known secret patterns.             |

---

## 22. Multi-stage build plan (supersedes §14)

Nine stages, each with a concrete deliverable and an acceptance test. Stages can overlap where noted; the critical path is **A → B → C → H**.

```
A (Bootstrap)
   └► B (Solo offline)
        └► C (Solo online + safety)
             ├► D (Self fine-tune)
             ├► E (Voice + always-on Claude)
             ├► F (File-IPC)
             └► G (Peer-bot coordination)
                  └► H (Untangle integration)
        I (Cloud vision)  — can land at any point after B
```

### Stage A — Bootstrap (mostly done)

**Goal:** harness installable on any Jetson; refs/mounts wired; planning.md in place.

| Step | Deliverable | Accept |
| --- | --- | --- |
| A.1 | Installer + CLI | `harness status` green on a clean machine |
| A.2 | refs/mounts | `harness refs sync` + `harness mounts link` idempotent |
| A.3 | planning.md | This file; reviewed by user |

### Stage B — Solo offline harness (no robot)

**Goal:** end-to-end stub trial loop. No ROS, no real LLM, no real bot.

| Step | Deliverable | Accept |
| --- | --- | --- |
| B.1 | `control/` package skeleton, pydantic schemas, redis bus, shm helper | `python -m harness_control.bus_smoke` round-trip |
| B.2 | Trial runner + fake sensors + fake robot + episode_writer | `harness loop run --stub` writes valid innate-os .h5 |
| B.3 | Logging tee (jsonl + W&B/HF stubs) | Every event in `runs/<id>/log.jsonl` validates against schema |
| B.4 | Claude planner (real, behind API key) + echo executor | `harness exp plan <skill> --n 5` produces a valid ExperimentPlan |
| B.5 | Consolidator + branch_manager (dry-run mode) | Generates a unified diff against a scratch innate-os clone |
| B.6 | Eval + PR agent | Synthetic-pass run yields PR draft; fail run does not |
| B.7 | `share/skills/create-agent/SKILL.md` + templates | `harness agent new evaluator demo` creates a runnable agent |

Stage exit: `harness exp run plan.json` works end-to-end on stubs.

### Stage C — Solo online + safety (talks to one real bot)

**Goal:** harness drives one real Maurice. Safety envelope and anatomy-aware sweep in place.

| Step | Deliverable | Accept |
| --- | --- | --- |
| C.1 | `obs_bridge` ROS 2 package (mirrors topics ↔ Redis) | `redis-cli psubscribe 'obs.*'` shows live joint state |
| C.2 | `harness_agent.py` in `innate-os/agents/` | Trial runner can command Maurice to home pose via primitives |
| C.3 | Safety envelope (joint, self-collision, ground) | Programmatic test moving into joint limit is aborted before contact |
| C.4 | `live_sweep` primitive in `skills/_primitives/` | Sweep one joint, abort via `on_event`, log per-tick state |
| C.5 | Real fast-LLM executor (Ollama, configurable model) | Sustained 8+ Hz tick rate under load |
| C.6 | Cord-state estimator + thresholds | Manual yaw of base by 720° fires `evt.cord_warning` |
| C.7 | First real evolution loop on `wave` skill (easiest) | 50 trials run, episodes saved in innate-os format, PR draft opened |

### Stage D — Self fine-tune (parallel-able with E/F after C)

**Goal:** the fast executor learns from its own good episodes; new adapters are A/B-promoted.

| Step | Deliverable | Accept |
| --- | --- | --- |
| D.1 | `sft_builder.py` trace→SFT converter | jsonl validates against trainer's schema |
| D.2 | LoRA training mode on `innate_training_node` (additive srv) | A toy 10-sample run completes, adapter file produced |
| D.3 | `adapter_swap.py` + Ollama Modelfile templating | New adapter loads; previous is preserved |
| D.4 | A/B promotion `lora_promote.py` | 20-trial interleave run; promotion gated on +5pp + CI > 0 |
| D.5 | HF push of adapter to `innate-inc/orchestrator-<bot>-lora` | New revision visible on HF |

### Stage E — Voice + always-on Claude (parallel after C)

**Goal:** bot speaks, listens, and a user-feedback daemon always has Claude warm.

| Step | Deliverable | Accept |
| --- | --- | --- |
| E.1 | `voice_agent.py` w/ Piper TTS | `redis-cli publish voice.say '{"text":"hi"}'` plays audio |
| E.2 | Whisper.cpp STT pipeline | Spoken phrase appears as `voice.heard` event |
| E.3 | Wake-word + addressing filter | Only "Maurice, …" is forwarded to feedback daemon |
| E.4 | `feedback_daemon.py` w/ Anthropic SDK + prompt caching | Spoken "Maurice, pause trial" → `evt.user_directive{kind:pause_trial}` |
| E.5 | Trial runner / planner consume `evt.user_directive` | Verified for: pause, edit_plan, freeze_skill, promote |
| E.6 | Daily token cap + Haiku-first triage | Synthetic flood doesn't blow budget; downgrades correctly |

### Stage F — File-IPC for codex / claude (parallel anytime after B)

**Goal:** codex and claude exchange work via files; harness can inject messages.

| Step | Deliverable | Accept |
| --- | --- | --- |
| F.1 | `ipc/` Maildir layout + conventions doc | A message round-trips through atomic rename + processing → done |
| F.2 | `harness ipc tail` live viewer | Shows ordered stream from all inboxes |
| F.3 | One real handoff: claude proposes patch → codex applies + tests | A PR is created via this path on the wave skill |
| F.4 | Janitor cron entry (suggested, not installed) | `.done/` older than 7 d is archived |

### Stage G — Peer-bot coordination

**Goal:** two Maurice bots take turns, narrate to each other, share data.

| Step | Deliverable | Accept |
| --- | --- | --- |
| G.1 | MQTT broker + `swarm_bridge.py` (Redis ↔ MQTT) | Bot-01's mirrored preview visible from bot-02 |
| G.2 | `role_agent.py` state machine + `harness swarm role` CLI | Two bots negotiate worker/watcher; never overlap |
| G.3 | Frame calibration ceremony (`harness swarm calibrate`) | Both bots agree on AprilTag pose within 2 cm / 2° |
| G.4 | `watcher_agent.py` with diagnostic narration | Watcher emits text + numeric corrections on stationary worker pose |
| G.5 | HF episode/replay sharing | Watcher pulls latest episodes from peer's HF dataset |
| G.6 | Shared-skill eval (peer accepts/rejects skill update) | Peer-divergence issue auto-filed when eval gap > 5pp |

### Stage H — Cord-untangle integration

**Goal:** first real bot-pair skill, end-to-end. Demonstrates everything in C+E+G.

| Step | Deliverable | Accept |
| --- | --- | --- |
| H.1 | Cord-wrap VLM analyzer module (uses watcher's camera) | Estimates wraps within ±0.3 turn on labelled test set |
| H.2 | `skills/untangle_from_cord/` (worker side) | Reacts to `swarm.narration.numeric` corrections |
| H.3 | Watcher narration template tuned for untangle | TTS phrases stay short, directional, with numeric deg |
| H.4 | First-pass live trial with one operator-supplied tangle | Bot self-clears within 60 s in 7/10 attempts |
| H.5 | Evolutionary pass (50 trials, varied wraps) | Success rate improves over baseline; PR opened |

### Stage I — Cloud vision (insertable after B; needed by H if local VLM insufficient)

**Goal:** route VLM/VLA/FoundationPose via remote endpoints.

| Step | Deliverable | Accept |
| --- | --- | --- |
| I.1 | `innate_cloud_msgs` additions (SemanticObs, VLATrajectory, StreamVision.srv) | Build clean; obs_bridge consumes them |
| I.2 | `innate_vlm` package (stub → live) | At 5 Hz, JPEG 224² → endpoint → `obs.semantic` round-trip < 250 ms p50 |
| I.3 | `innate_pose` (FoundationPose client) | 6DoF pose published on staged scene |
| I.4 | `innate_vla` (skeleton; live when endpoint chosen) | Receives action chunks; bridge mirrors to `obs.vla` |

---

## 23. Updated open decisions (supersedes §13)

The list grew. Items #1–#10 are from §13; #11–#22 are new. Numbered so we can resolve them one by one.

1. **Local LLM runtime** for the fast executor — Ollama (default) vs vLLM vs llama.cpp vs MLC. Recommend: **Ollama** for simplicity; revisit if latency is an issue.
2. **Local bus** — Redis (recommended). Alternative: ZMQ.
3. **How Claude is called** — SDK from Python (planner, consolidator, feedback_daemon) vs CLI subprocess. Recommend: **SDK with prompt caching** for daemons; **CLI** for free-form planning sessions.
4. **Fast-loop rate** — 10 Hz / 1 Hz default. Configurable. Confirm.
5. **`obs_bridge` location** — `ros2_ws/src/cloud/obs_bridge/` per the constraint, or relax for this one package and put it in `maurice_bot/`. Recommend: relax for this one.
6. **PR auto-open threshold** — +10pp success rate, n≥20. Tunable.
7. **HF org/namespace** — `innate-inc/skill-<name>` and `innate-inc/orchestrator-<bot>-lora`. Confirm visibility.
8. **Rosbag storage** — B2 → fallback local. Acceptable, or prefer HF LFS / S3?
9. **Reset is a skill or a primitive?** — per-skill `reset.py` (recommended), with shared `_primitives/reset_home.py` for arm-home.
10. **Manual approval gate** — keep training-run approval; harness auto-opens PRs but never auto-merges. Confirm.
11. **Cross-bot transport** — MQTT (recommended) vs Redis-over-Tailscale vs custom WebSocket. MQTT has QoS + last-will; matters when a bot drops.
12. **TTS engine** — Piper (recommended, fast, light) vs Coqui XTTS (better quality, heavier).
13. **STT engine** — Whisper.cpp `base.en` (recommended) vs `small.en`. Trade-off latency vs WER.
14. **Always-on Claude tier** — Haiku triage → Opus escalation (recommended) vs always-Opus. Cost vs latency.
15. **Self-FT cadence** — after every experiment (50 trials)? Or once a week? Recommend: **trigger on N keepers ≥ 500**, not on a wall clock.
16. **Per-skill vs per-bot LoRA adapters** — per-skill is safer (no cross-skill regression). Per-bot is simpler. Recommend **per-skill**.
17. **Worker/watcher turn length** — N=10 trials each before swap (default). Or single-trial alternation. Confirm.
18. **Frame calibration cadence** — every 8 h / on-base-move-5cm (recommended), vs every session, vs on demand only.
19. **Cord-wrap thresholds** — warn 720°, abort 1080° (default). Confirm; depends on Maurice's actual cord length and stiffness.
20. **Peer-divergence policy** — auto-file issue (recommended) vs auto-rollback vs silent. We default to "file and wait for human."
21. **MQTT broker host** — bot-01 (recommended for two-bot dev) vs a third box (cleaner long-term). Tailscale-only either way.
22. **Anatomy spec source** — read URDF from `innate-os/ros2_ws/src/maurice_bot/maurice_description/` (recommended) vs hand-write capsules. URDF gives us joint limits + meshes for free.

---

---

## 24. 10-agent parallel build matrix

How we actually build this with ten Claude instances running at once, without them stepping on each other.

### 24.1 The Spine — write this **before** spawning anyone

A small set of files that every other agent imports from. The Spine is short, opinionated, and committed first. Once it lands, agents can fan out.

```
control/
├── pyproject.toml                          # deps + entry points
├── harness_control/
│   ├── __init__.py
│   ├── schemas.py                          # ALL pydantic models from §8 + §25
│   ├── contracts.py                        # ABCs every component implements
│   ├── channels.py                         # string constants for every redis/mqtt topic
│   ├── config.py                           # env-var + state/config.yaml loader
│   ├── ids.py                              # ULID/exp_id/trial_id helpers
│   ├── bus_iface.py                        # Bus protocol (Redis impl in agent 1)
│   ├── shm_iface.py                        # Shm protocol (impl in agent 1)
│   ├── testing.py                          # fixtures: InMemoryBus, fake Clock, scratch dirs
│   └── cli.py                              # `harness` subcommand registry (decorator)
└── tests/spine/
    ├── test_schemas.py                     # round-trip every model
    ├── test_contracts.py                   # ABCs match their docstrings
    └── test_inmemory_bus.py                # confirm fixtures work
```

Plus:

```
runs/.gitkeep
state/config.example.yaml
state/secrets/.gitkeep                      # secrets dir, gitignored
.gitignore                                  # state/secrets, .venv, runs/<old>, ipc/*/done
.editorconfig
```

The Spine establishes:

- **Every data model.** No agent invents a new schema field.
- **Every ABC.** Every component (Sensor, Robot, Planner, Executor, Voice, etc.) is implemented against a Spine ABC. Agents cannot import each other's modules — only the Spine.
- **Every channel name.** `channels.OBS_PROPRIO = "obs.proprio"`. No string literals scattered around.
- **The CLI plugin point.** `from harness_control.cli import register; @register("loop", "run") def cmd_loop_run(...)` — each agent's CLI commands self-register at import time.
- **An in-memory bus.** `testing.InMemoryBus` is a synchronous Bus impl. Every agent's unit tests use it; no Redis dep at test time.

Total Spine LoC budget: ~800 lines (schemas heavy, everything else light). I'll write the Spine before spawning anything, push it to a `spine/` branch, and start the 10 agents off that branch.

### 24.2 File partitioning — zero overlap

Each agent owns a **disjoint** set of files. The rule: an agent may *read* the Spine and any committed artifact, but may only *write* under its own directory. Cross-agent imports go through the Spine's ABCs/channels — never directly.

| Agent | Subject (Stage refs from §22) | Owns                                                                 | Reads                                       |
| ----- | ----------------------------- | -------------------------------------------------------------------- | ------------------------------------------- |
| **1** | Bus + shm + swarm bridge      | `control/harness_control/bus_redis.py`, `shm_fs.py`, `swarm/swarm_bridge.py`, tests   | Spine                                       |
| **2** | Trial runner + fakes + episode writer (B.2) | `control/harness_control/trial_runner.py`, `sensors_fake.py`, `robot_fake.py`, `episode_writer.py`, tests | Spine, channels |
| **3** | Logging tee + sinks (B.3)     | `logging/harness_logging/{writer,wandb_sink,hf_sink,rosbag_sink,tee}.py`, `schema.json`, tests | Spine            |
| **4** | Claude slow planner + consolidator (B.4 slow, B.5) | `control/harness_control/planner_claude.py`, `evolution/harness_evolution/{consolidate,propose_skill,prompts}/`, tests  | Spine |
| **5** | Fast executor + Ollama + cloud-client stubs (B.4 fast, C.5, I stubs) | `control/harness_control/{executor,llm_local,llm_cloud,cloud_clients/*}.py`, tests | Spine |
| **6** | Branch manager + PR agent + eval (B.5, B.6) | `evolution/harness_evolution/{branch_manager,pr_agent,eval,policies,lora_promote}.py`, tests | Spine |
| **7** | Voice + feedback daemon (E)   | `control/harness_control/voice/{tts,stt,voice_agent}.py`, `evolution/harness_evolution/feedback_daemon.py`, tests | Spine |
| **8** | File-IPC + agent templates + create-agent skill (F, B.7) | `control/harness_control/ipc.py`, `agents/{templates/*,registry.yml,README.md}`, `share/skills/create-agent/SKILL.md`, tests | Spine |
| **9** | Safety envelope + cord + live_sweep + anatomy loader (C.3, C.4, C.6) | `control/harness_control/{safety_envelope,cord_state,anatomy,live_sweep}.py`, tests | Spine |
| **10**| Peer-bot coord + narration + frame cal + self-FT scaffold (D, G data side) | `control/harness_control/swarm/{role_agent,watcher_agent,frame_cal,narration}.py`, `control/harness_control/sft/{builder,adapter_swap}.py`, tests | Spine |

Conflict-free by construction: **no two agents write to the same path**. Two agents (1 and 10) both touch `swarm/` — but agent 1 owns `swarm_bridge.py`, agent 10 owns the rest. Documented in CODEOWNERS.

### 24.3 Spawn plan

```
T+0   me     write Spine, commit, push to spine/spine-init
T+5   me     spawn 10 Agent calls in parallel (single message, ten Agent tool uses)
              each gets the same prompt template w/ {agent_id, owned_paths, acceptance_test, contract_refs}
              each runs in its own git worktree off spine/spine-init
T+~~  agents work; each agent's exit produces a worktree path and branch
T+done me   integrate: cherry-pick or merge each agent's branch into spine/integration in order
              (mostly conflict-free; only files that touch CLI registration or shared YAML may need 1-line edits)
              run full pytest at each integration step; bisect to the offending agent if anything breaks
T+ack me    open one PR (per-agent commits preserved); attach this planning doc; tag the user
```

### 24.4 The spawn prompt template

Every agent gets the same skeleton, filled per row in §24.2:

```
You are Agent {agent_id} of 10 building the learning-harness control package.
Owned paths (write only here): {owned_paths}
Read but do not edit: Spine files listed in §24.1, plus any files already committed by integration.
Imports: only from harness_control (Spine) and your own modules.
Interfaces you implement: {contracts}
Channels you publish/subscribe to: {channels}
Acceptance test (pytest path): {accept_test_path}
Phase 1 only: no real ROS, no real robot, no GPU. Use Spine's InMemoryBus for tests.
Hard rules:
  - Never edit Spine files. If the Spine seems wrong, leave a comment + open `concerns.md` in your dir.
  - Every public function has a type-annotated signature and a one-line docstring.
  - All errors propagate as `harness_control.errors.<Specific>Error`; no bare `Exception`.
  - Tests must pass `pytest control/tests/{your_subset} -q` before you exit.
  - Budget: ~600 LoC implementation + ~300 LoC tests. If you blow past, write less.
Concerns: if you need a Spine change, write it in `concerns.md` and stop — do not patch the Spine.
Output: produce the files; print a short summary; exit.
```

### 24.5 Integration sequence

Order matters slightly even with disjoint files (CLI registration order is the main one):

```
1  → spine/integration   (Bus + shm + swarm bridge)             — unlocks everyone
2,3,8 → spine/integration (trial runner + logging tee + ipc)    — unlocks runtime smoke test
9    → spine/integration (safety + cord)                        — unlocks executor wiring
5    → spine/integration (executor + Ollama + cloud stubs)
4    → spine/integration (planner + consolidator)               — unlocks planning smoke test
6    → spine/integration (branch + PR + eval)                   — unlocks evo dry-run
7    → spine/integration (voice + feedback)                     — independent
10   → spine/integration (peer coord + sft scaffold)            — last; touches narration channels created by 1
```

Each integration step runs `pytest -q` plus a smoke script `scripts/smoke_phase1.py` that drives the in-memory bus end-to-end.

### 24.6 Phase-2 follow-up (separate run, 5 agents)

innate-os has ROS build steps that make a single integration safer. After Phase 1 lands, a second round spawns 5 agents working from a single innate-os worktree:

| Agent | Owns                                                                              |
| ----- | --------------------------------------------------------------------------------- |
| **2.1** | `ros2_ws/src/cloud/obs_bridge/` (new package)                                    |
| **2.2** | `ros2_ws/src/cloud/innate_cloud_msgs/` additions (additive only)                 |
| **2.3** | `ros2_ws/src/cloud/innate_{vlm,vla,pose}/` skeletons                             |
| **2.4** | `innate-os/agents/{harness_agent,role_agent,watcher_agent,voice_agent}.py`       |
| **2.5** | `innate-os/skills/_template/`, `_primitives/live_sweep.py`, `untangle_from_cord/` skeleton |

This is a smaller fan-out because ROS build order forces serial integration in places.

---

## 25. Peer narration protocol

How the watcher talks to the worker — and how it lands in the worker's next decision. Designed so the *human listening in* gets the same signal as the worker LLM.

### 25.1 Three streams, one event

Every narration emits **simultaneously** on three streams:

```
                           ┌── swarm.narration.text     → TTS plays out loud
watcher emits NarrationEvent ─── swarm.narration.numeric  → JSON to worker's obs.semantic
                           └── swarm.narration.intent    → log/record only (optional self-narration)
```

The TTS path makes it "out loud" so the human + the watcher's own mic confirm the message. The numeric path is what the worker's executor actually conditions on. Both carry the same `id` so we can reconcile and log latency.

### 25.2 NarrationEvent schema

```jsonc
{
  "id":              "01JC...",                  // ULID — links text/numeric streams
  "src":             "maurice-02",
  "dst":             "maurice-01" | "*",
  "ts":              1715890245.123,
  "valid_until_seq": 250,                        // worker frame at which this expires
  "urgency":         "routine" | "correct" | "abort",
  "confidence":      0.82,                       // [0,1] watcher's self-estimate
  "narration":       "rotate wrist negative 12 degrees",  // ≤ 15 words, imperative
  "corrections": {
    "ee_translation_m":  [0.05, 0.0, -0.03],
    "ee_rotation_rpy":   [0.0, 0.0, -0.21],
    "joint_deltas_rad":  {"j5": -0.21},
    "warnings":          ["near_joint_limit:j2", "cord_wrap_540deg"],
    "abort":             false
  },
  "references": [                                // "check your logs"
    {"kind": "trial",   "id":  "exp-…/0023", "reason": "same wrist drift, see corrections"},
    {"kind": "episode", "path": "skills/pick_socks/episodes/exp-…/0024.h5"},
    {"kind": "doc",     "path": "innate-docs/software/skills/manipulation.md#wrist-drift"}
  ],
  "trace": {
    "watcher_obs_seq": 12047,
    "vlm_model":       "innate_vlm@v3",
    "frame_path":      "/tmp/harness-shm/exp-…/watch_0042/cam_2/0247.jpg"
  }
}
```

### 25.3 Urgency tiers — semantics

| Urgency  | Worker behavior                                                          | TTS pacing | Worker LLM cost                                                   |
| -------- | ------------------------------------------------------------------------ | ---------- | ----------------------------------------------------------------- |
| `routine` | Folded into next prompt as context; LLM may or may not act on it.        | Normal     | No extra call; lives in the next-tick template.                   |
| `correct` | Force-route through fast LLM at this tick; bias the action by the delta. | Slightly louder | One extra fast-LLM call this tick if not already scheduled.       |
| `abort`  | Immediately emit `safety_retreat`; ignore the plan; drain the queue.     | Interrupt-priority TTS | No LLM call — handled by safety envelope directly.                |

`abort` bypasses the LLM entirely. The other tiers are *suggestions* the LLM is free to weigh.

### 25.4 The "check your logs" pattern

Narration can reference past artifacts. The references resolve like this:

- **`kind: "trial"`** — worker looks up the trial in `state/experiments.sqlite`, retrieves its `summary` row and the consolidator's notes. One sentence summary is pre-extracted; full episode is fetched on demand.
- **`kind: "episode"`** — path is to a local .h5 (or HF dataset URI). Worker may pull a single observation frame from it for visual reference; not a full replay.
- **`kind: "doc"`** — markdown path inside `innate-docs` (or `innate-os`). Worker pulls the relevant heading section.

These are *resolved by the executor's pre-prompt step* (not by the LLM tool-calling) so latency is predictable. Max 3 references included per tick; older ones drop first.

### 25.5 Self-narration ("I'm about to do X")

The worker narrates its own intent on `swarm.narration.intent`. This is **not** TTS — it's logged and visible to the watcher's narration model so the watcher knows what the worker thinks it's doing. Format:

```jsonc
{ "src": "maurice-01", "intent": "approach sock from above and grasp center seam", "horizon_s": 2.0, "plan_id": "..." }
```

Watcher's narration template (§26.3) takes this as input: "the worker thinks it's doing X; I see Y; emit a correction."

### 25.6 Turn handover signals

Embedded in narration when applicable:

```jsonc
{ "urgency": "routine", "narration": "I see the object clearly now — your turn",
  "turn_request": { "give_to": "self", "after_trial": true } }
```

Turn-management is handled by `role_agent.py` consuming these. Never abrupt mid-trial.

### 25.7 What the human hears

The human in the room hears the watcher's TTS at conversational volume. The worker's own actions are *also* audible because the worker self-narrates on big events ("starting trial", "I am retreating") — at lower volume to keep the watcher's narration dominant. We deliberately do not narrate at every tick; budget is **≤ 1 utterance every 2 seconds** per bot, ranked by urgency.

---

## 26. Local-LLM action template (residual-action standard)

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

## 27. Real-time tiers — the 10 ms correction reality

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

## 28. Plans as first-class versioned artifacts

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

## 29. Three-LLM orchestration — Claude, Codex, Ollama

A clear division. The single rule:

> **Each model has a domain. They communicate by writing to channels and files. None of them is a control-plane peer of another during a live trial.**

### 29.1 Domain matrix

| Job                              | Owner            | Why this owner                                              |
| -------------------------------- | ---------------- | ----------------------------------------------------------- |
| Per-tick action chunk            | **Ollama**       | Must be fast; small context; predictable.                   |
| Per-tick watcher narration       | **Ollama**       | Same.                                                       |
| Plan generation (pre-trial)      | **Claude**       | Reasoning, schema fluency, judgment.                        |
| Plan amendment (live)            | **Ollama**       | Latency.                                                    |
| Consolidation (post-trial)       | **Claude**       | Long-context reasoning across many traces.                  |
| Skill code edits                 | **Codex**        | Code generation + can run tests; CLI is the right tool.     |
| PR descriptions / branch policy  | **Claude**       | Writing + judgment.                                         |
| User-feedback interpretation     | **Claude (Haiku) → Opus** | Conversational warmth, escalation on hard cases.     |
| LoRA dataset prep                | **Codex**        | Data wrangling code.                                        |
| Failure triage / labeling        | **Claude (Haiku)**| Cheap classification at scale.                              |
| Agent template creation          | **Claude (via skill)**| §11.4 already.                                          |

### 29.2 Live-trial isolation

During a trial, **only the fast LLM is in the loop**. Claude and Codex are explicitly off-path:

- Claude may have produced the plan; once the trial starts, Claude is not consulted.
- Codex cannot modify any file the running trial reads.
- A `state/trial_active.lock` file blocks Codex's IPC inbox processing of any "edit skills/<current>" message until the trial completes.

Mid-trial Claude calls are restricted to:
- the always-on feedback daemon (Haiku) reacting to a user voice command, which writes a `user_directive` to the bus — and even those are bounded (§18.3) and never directly issue actions.

### 29.3 Handoff patterns (file IPC)

The three pre-defined message kinds across `~/.learning-harness/ipc/`:

#### 29.3.1 Claude → Codex: `apply_patch`

```jsonc
{
  "id": "01JC...",
  "from": "claude",
  "to":   "codex",
  "kind": "apply_patch",
  "ts":   "...",
  "body": {
    "exp_id":    "exp-…",
    "skill":     "pick_socks",
    "branch":    "skill/pick_socks/exp-…",
    "rationale_md": "runs/exp-…/proposal.md",
    "patch":     "runs/exp-…/proposal.diff",            // unified diff
    "tests":     ["pytest -q skills/pick_socks/tests/"],
    "ack_channel": "claude"
  }
}
```

Codex applies, runs tests, writes outcome to `ipc/claude/inbox/<id>-apply_patch-result.json`.

#### 29.3.2 Codex → Claude: `patch_result`

```jsonc
{
  "id":   "01JC...-result",
  "from": "codex", "to": "claude",
  "kind": "patch_result",
  "body": {
    "ref":         "01JC...",
    "applied":     true,
    "commit_sha":  "abc1234",
    "tests_passed":true,
    "test_log":    "ipc/codex/archive/01JC-tests.log",
    "files_touched": ["skills/pick_socks/skill.py","skills/pick_socks/metadata.json"]
  }
}
```

#### 29.3.3 Harness → Claude: `consolidate_request`

```jsonc
{
  "id": "...",
  "from": "harness",
  "to":   "claude",
  "kind": "consolidate_request",
  "body": {
    "exp_id":      "exp-…",
    "skill":       "pick_socks",
    "dossier_dir": "runs/exp-…",
    "n_trials":    50,
    "out_dir":     "runs/exp-…/consolidation/"
  }
}
```

Claude writes back `consolidate_result` with `proposal.md`, `proposal.diff`, `summary.md`, and optionally an `apply_patch` to `codex/inbox` directly (chained handoff).

### 29.4 Why files for Claude↔Codex

- **Auditable.** `ls ipc/*/archive/` shows every interaction.
- **Re-playable.** A bug investigation can replay the exact sequence.
- **Survivable.** Either daemon can restart mid-handoff without losing state.
- **Schemed.** JSON-Schema validates every message; no ad-hoc text.
- **Manual injection.** Drop a file by hand to force a step.

### 29.5 Non-interference rules (the bright lines)

1. **Ollama never writes to `~/.learning-harness/`** (except `runs/<id>/llm_traces/`). It can't write skill code, can't open PRs.
2. **Claude never writes to `ipc/harness/` to run shell commands.** It proposes; Codex executes.
3. **Codex never edits `~/.learning-harness/control/` or `lib/`.** Codex can only touch innate-os files matched against `skill_paths` allowlist.
4. **Trial-active lock.** While `state/trial_active.lock` exists, no IPC consumer touches that trial's skill files.

These rules are enforced by the IPC dispatcher, not by goodwill.

---

## 30. Failure-dominated learning (most trials will fail)

Assumption: first 1000 trials are ~80% failures. The harness has to thrive on this.

### 30.1 Failure taxonomy (auto-classified at trial close)

```
outcome:
  success
  failure:
    timeout                  — wall-clock cap hit; no progress predicate fired
    no_progress              — metric stagnated > 5 s
    safety_retreat           — envelope aborted action
    self_collision_near      — distance < 5 cm to capsule
    joint_limit_hit          — soft stop crossed
    cord_overwrap            — cord_state.wrap > abort_thresh
    object_lost              — VLM/track loss after acquisition
    object_never_acquired    — never satisfied "object_visible" predicate
    peer_aborted             — watcher emitted abort
    executor_down            — fast LLM crashed or hard-late
    bridge_stalled           — > 100 ms obs gap > 2 s
    user_aborted             — directive
    exception                — uncaught
```

Classifier: deterministic when possible (timeouts, joint hits, cord aborts, exceptions). Ambiguous cases (object_lost vs no_progress) go to **Claude-Haiku** in a batch (cheap; one call per ~20 trials).

Every trial gets exactly one outcome label. Stored in TrialResult; used everywhere downstream.

### 30.2 Near-miss detection

The most valuable failures are **near-misses**: success predicate almost fired. Detect by:

```
near_miss = (outcome != success) AND (max_progress_metric / success_threshold) > 0.85
```

Near-misses get **priority** in SFT pairing (a near-miss paired with a similar success gives a clean DPO pair) and in consolidator attention.

### 30.3 DPO pairing strategy

For DPO fine-tuning of the fast LLM:

- **Pair** `(s, a_success, a_failure)` where both came from similar observations within the same skill.
- Similarity metric: cosine on `(qpos, ee_pose, semantic_summary_embedding)`; threshold 0.85.
- **Discount factor**: action distance ≤ 0.3 in the chosen norm to avoid pairing wildly different decisions.
- We aim for 1 success per 5 failures — that's our pairing budget. We don't try to extract DPO pairs from the first batch where success rate is < 5%.

### 30.4 Episode-cheap mode

The first N trials (default N=200, per skill) run in **episode-cheap mode**:

- No rosbag recording.
- Image stream downsampled to 320×240, 3 Hz (instead of 480×640, 10 Hz).
- Sidecar logs full; HDF5 still written but minimal.
- LLM rationale text not logged on every tick (sample 1 in 5).

Trade: lose ~80% of disk volume; lose ~40% of fidelity for retrospective analysis. But we get to iterate fast and avoid filling the Jetson SSD before the first useful skill emerges.

Promotion: a trial is **upgraded** to "rich-mode" replay if it's a success or a near-miss. We keep a tail buffer in RAM (last 30 s of full-fidelity obs) and dump it on outcome=success/near-miss so we have the full record retroactively. This is essential — you can't decide a trial was interesting until it's over.

### 30.5 Exploration policy

Each ExperimentPlan declares a `mix`:

```yaml
mix:
  baseline:    0.6        # plan-only, low-temp fast LLM
  guided:      0.2        # plan + peer narration
  exploratory: 0.2        # higher-temp fast LLM, watcher silent unless abort
```

Exploratory trials produce diversity but worse success rates; they're tagged so SFT can downweight or exclude.

### 30.6 Recovery skills are mandatory

Without a `_primitives/reset_safe_home.py`, every failure becomes a human-reset event. We require:

- **`reset_safe_home`** — universal arm-home, base-park. Runs first; if it fails, human is paged.
- **Per-skill `reset.py`** — scene reset (object back into start pose) where the bot can do it.
- **Human-reset events** are tracked in `state/experiments.sqlite`; experiments that hit > N=10 human resets per 50 trials are auto-paused.

---

## 31. Episode annotations & session state

The canonical episode `.h5` is **immutable once written**. The fast LLM still wants to mark notable moments and tag actions. Solution: sidecar files written in parallel.

### 31.1 Sidecar files

For each trial `runs/<exp>/trials/<n>/`:

| File                | Writer                      | Content                                                            |
| ------------------- | --------------------------- | ------------------------------------------------------------------ |
| `trial.json`        | trial_runner                | TrialSpec + TrialResult                                            |
| `plan_history.jsonl`| plan_manager                | every PlanVersion, applied or rejected                             |
| `actions.jsonl`     | reflexive_loop              | every executed action target with timestamp + safety verdict       |
| `chunks.jsonl`      | executor (tactical)         | every emitted chunk from fast LLM + preempt outcome                |
| `narration.jsonl`   | watcher_agent (if peer)     | every NarrationEvent emitted at this trial                         |
| `annotations.jsonl` | fast LLM (worker)           | "interesting moment" tags, free-form (§31.2)                       |
| `log.jsonl`         | logging tee                 | all LogEntry events                                                |
| `llm_traces.jsonl`  | executor                    | prompt template version + filled prompt + response (sampled in cheap mode) |
| `episode.h5`        | episode_writer              | the canonical innate-os format file                                |
| `bag.mcap`          | bridge (rich-mode only)     | full ROS bag                                                       |
| `videos/cam_N.mp4`  | bridge (rich-mode only)     | H.264 from JPEG stream                                             |

### 31.2 Annotations from the fast LLM

The fast LLM can opt to emit an annotation in its tick response:

```jsonc
{ "kind": "joint_chunk", "..": "..",
  "annotate": {
    "tag": "near_miss",
    "note": "gripper closed 8mm low; object slipped on contact",
    "links": [{"kind":"obs","seq":247}]
  }
}
```

These accumulate in `annotations.jsonl`. Consolidator (Claude) reads them. They become **labels for the SFT pair builder** ("this action was self-annotated as a near-miss").

### 31.3 What the fast LLM can interact with mid-trial

Permitted writes from Ollama tick:
- `ctl.plan.amend` — propose plan amendment (subject to PlanManager).
- `evt.annotate` — write to `annotations.jsonl`.
- `act.cmd` / `act.chunk` — emit action target.

Forbidden writes from Ollama tick:
- Any file under `~/.learning-harness/control/` or `lib/`.
- `episode.h5` (read-only mid-trial; written once at close).
- `state/experiments.sqlite` (only the trial_runner writes).
- IPC inboxes for Claude/Codex (the fast LLM doesn't talk to them).

### 31.4 Session state

A `session.json` lives at `runs/<exp>/session.json` and tracks:

```jsonc
{
  "exp_id": "...",
  "started_at": "...",
  "active_trial": "0042" | null,
  "current_plan_id": "01JC...",
  "current_plan_version": 7,
  "trial_active_lock": true,
  "mode": "rich" | "cheap" | "exploratory",
  "models": {
    "fast_llm":   "qwen2.5:3b-orch-v3",
    "claude":     "claude-opus-4-7",
    "watcher_llm":"qwen2.5:3b-watch-v2"
  },
  "peer":   { "id": "maurice-02", "online": true, "role": "watcher" }
}
```

The reflexive loop reads `current_plan_id` at the start of each tick. PlanManager updates it atomically.

---

## 32. Logging templates v2 (event types + retention)

A tightening of §8.7 now that we have plan amendments, chunks, narration, IPC, and three model tiers.

### 32.1 Event-name conventions

Dotted; `<domain>.<noun>.<verb>` or `<domain>.<noun>`. Examples:

```
trial.start         trial.stop          trial.success
plan.amend.proposed plan.amend.applied  plan.amend.rejected
chunk.issued        chunk.consumed      chunk.preempted
action.emitted      action.clipped      action.aborted
safety.warn         safety.abort
cord.warn           cord.abort          cord.reset
narration.text      narration.numeric
peer.role           peer.calibrated
ipc.message
llm.call            llm.late            llm.invalid
sft.pair            sft.adapter.swap
voice.say           voice.heard
user.directive
degrade.start       degrade.end
```

Grep-able. New event names go in `harness_control/channels.py` as constants; agents never invent strings.

### 32.2 Action-tick log line (full schema)

```jsonc
{
  "ts":       "...",
  "comp":     "reflexive",
  "event":    "action.emitted",
  "trial_id": "...",
  "seq":      247,
  "plan_id":  "01JC...",
  "plan_ver": 7,
  "chunk_id": "01JD...",
  "target":   {"kind":"joint", "vec":[...]},
  "safety":   {"verdict":"ok"},
  "obs_age_ms": 8,
  "ll m_in_flight": false,
  "data": {}
}
```

A trial accumulates ~100 of these per second. At 60 s trial, that's 6000 lines, ~1 MB jsonl. Compressible to ~100 KB gzipped.

### 32.3 LLM trace line (prompt + response)

In rich mode: every tick. In cheap mode: 1 in 5 sampled, always sampled at narration-receipt and plan-amendment events.

```jsonc
{
  "ts":        "...",
  "comp":      "executor",
  "event":     "llm.call",
  "trial_id":  "...",
  "seq":       247,
  "model":     "qwen2.5:3b-orch-v3",
  "prompt_template": "worker.v1",
  "prompt_hash":     "sha256:…",
  "prompt_size":     1843,            // tokens
  "response_size":    47,
  "latency_ms":       142,
  "response_valid":   true,
  "response":  {/* the parsed Action/Chunk + rationale */},
  "filled_in": "runs/.../llm_traces/0247.txt"   // optional full text
}
```

### 32.4 Tiered retention

| Tier        | Local retention                                    | Pushed to                              |
| ----------- | -------------------------------------------------- | -------------------------------------- |
| trial.json  | forever (committed to repo for successful trials)  | git history                            |
| plan_history.jsonl | 30 days local                                | HF dataset with episode                |
| actions.jsonl | 30 days local                                    | HF dataset (compressed)                |
| chunks.jsonl | 30 days local                                     | HF dataset (compressed)                |
| narration.jsonl | 30 days local                                  | HF dataset                             |
| annotations.jsonl | forever (small)                              | HF dataset                             |
| log.jsonl   | 14 days local rotating                             | --                                     |
| llm_traces.jsonl | 14 days local rotating (rich) / 30 days (cheap) | HF (sampled)                      |
| episode.h5  | forever for keepers; reaper deletes losers > 14 days | HF dataset                          |
| bag.mcap    | 7 days local                                       | B2 / S3 / HF LFS                       |
| videos/*.mp4 | 7 days local                                      | HF media (sampled)                     |

A daily `harness log gc` enforces retention. Configurable in `state/retention.yaml`.

### 32.5 Logging templates and code

Every component imports a logger factory:

```python
from harness_control.logging import get_logger
log = get_logger("trial_runner")          # binds comp="trial_runner"
log.event("trial.start", trial_id=..., data={...})
```

The factory writes through `evt.log` Redis publish AND a direct jsonl handle. Output is always one schema-validated line. Validation is on by default (lazy via msgspec).

### 32.6 The "fixed slots" rule

Every LogEntry has exactly the fields in §8.7 + the §32.2 schema. Anything component-specific goes in `data`. **No new top-level fields** introduced by individual agents. Stops field-explosion when 10 agents are writing logs.

---

## 33. Open decisions (round 3)

Continuing from §23.

23. **Reflexive loop runs in a thread or a separate process?** Thread is simpler; process is GIL-safe and survives Python heap pauses. Recommend **process** with shared memory for the obs cache (via `multiprocessing.shared_memory`); 100 Hz then survives a GC pause in the executor.
24. **Action chunk horizon.** 500 ms / 5 targets default. Tunable per skill in metadata.json.
25. **Fast-LLM call cancellation.** Anthropic-style HTTP cancellation OR fire-and-forget with a TTL flag? Ollama supports `keep_alive`; we use `httpx.Client().stream(...).iter_bytes(timeout=0.2)` and abandon. Recommend **client-side timeout, abandoned result discarded**.
26. **PlanManager service vs in-process.** Recommend in-process function — no IPC overhead — but expose a Redis API for telemetry (`plan.current`).
27. **Trial-active lock semantics.** A file is fragile to crashes. Recommend a small TTL key in Redis (`lock:trial:<bot>`), `EXPIRE 600`. Combined with a heartbeat from trial_runner. Codex IPC consumer checks this.
28. **Failure label cadence.** Per-trial via Haiku, or batched nightly? Recommend **per-trial Haiku** for ambiguous outcomes (so consolidator pass has clean labels); batched only if cost runs hot.
29. **Episode-cheap promotion buffer size.** 30 s of full-fidelity obs in RAM ≈ 800 MB at 10 Hz. Too big? Cap at 15 s (≈ 400 MB) and accept some loss on long trials. Confirm or compress (JPEG already cheap).
30. **Per-skill vs global fast-LLM adapter?** §17 said per-skill. We could also do **per-skill-family** (manipulation vs locomotion vs comms) — saves swap cost. Confirm.
31. **DPO vs SFT only.** DPO is harder to do well with noisy outcome labels. Recommend **SFT-first** on the top 20% successes; introduce DPO once we have ≥ 500 paired near-miss/success episodes.
32. **Plan amendment rate limits.** Defaults: 2 Hz fast_llm, 1 Hz user. Confirm.
33. **Trace sampling in cheap mode.** 1-in-5 default. Always sample around amendment / narration / outcome events. Confirm.
34. **MQTT QoS for narration.** QoS 1 (at-least-once) for `narration.*`. Duplicates are OK because each NarrationEvent has an ID we dedup on. Confirm.
35. **Codex CLI invocation.** Headless via `codex --print` or via a long-running daemon? Recommend headless one-shot per Maildir message — easier to reason about; matches Claude's pattern.

---

## 34. The rule of the room (v2)

> **Tiers.** Reflexive (<10 ms) is pure code; Tactical (50–200 ms) is Ollama; Strategic (seconds+) is Claude. None of them does another's job during a live trial.
>
> **Plans are versioned.** Anyone who changes a plan does it through PlanManager. Anyone who reviews a trial reads `plan_history.jsonl`.
>
> **Failures are data, not noise.** Every trial gets a typed outcome label, every near-miss is preserved, every annotation is kept forever.
>
> **The peer is one obs channel among many.** Worker conditions on narration; safety still has the last word.
>
> **Speak rarely, log everything.** TTS budget is one utterance per 2 s; log budget is unlimited but tiered.
>
> **Three models, one Maildir.** Claude proposes, Codex executes, Ollama lives. They don't talk to each other; they leave letters.
>
> **Interrupts have authority levels (§35).** Higher level preempts lower; same level is FIFO; atomic segments delay non-emergency interrupts to their boundary.
>
> **Voice is the redundant abort channel.** Hearing your name + "STOP" works even when MQTT is dead.

Put this paragraph at the top of every agent's system prompt.

---

## 35. Interrupts — the authority model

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

## 36. Live Claude orchestration — `/loop`, `Monitor`, `schedule`

Claude Code natively supports patterns that change parts of §18 and §29:

- **`/loop`** — a Claude session that runs an iteration, then either waits `interval` or calls `ScheduleWakeup` with its own pacing. Effectively a long-running daemon with judgment.
- **`Monitor`** — streams stdout from a background process. Every line is a notification Claude reacts to. Useful for tailing the event bus without polling.
- **`Bash run_in_background: true` / `Agent run_in_background: true`** — spawns background work; Claude is notified at completion (and via Monitor while running).
- **`CronCreate` / scheduled routines** — recurring remote agents on cron.
- **`Skill` invocation** — Claude can invoke a skill (e.g., `/security-review`) inline.

Implication: several "always-on" pieces of the harness become **/loop Claude sessions plus tail scripts**, not custom Python daemons.

### 36.1 What Claude /loop *is* and *isn't* good for

Good:

- Strategic-tier work that needs judgment: consolidation, plan editing, PR descriptions, surprising-event triage.
- Long-running narrative coherence (the loop knows what happened earlier this session).
- React-to-events that arrive at < 1 Hz where seconds of latency is fine.
- Parallel sub-agents via `Agent` calls when each chunk is independent.

Not good:

- Per-tick decisions (Ollama tier).
- High-throughput labeling (use Codex one-shots or local classifiers).
- Anything that has to survive a rate-limit hiccup (Anthropic shared rate limits across sessions).
- Anything sub-second (network + model time dominate).
- Hard-realtime control (never).

Concretely: **a /loop Claude is the always-on Claude from §18.3. The "feedback daemon" we were going to build in Python becomes a /loop prompt plus a small tail script.**

### 36.2 Pattern A — always-on feedback /loop

Replaces `feedback_daemon.py`.

```sh
# In a long-running terminal on the host:
claude
> /loop                 # no interval — self-paced
> You are the always-on feedback Claude for bot ${HARNESS_BOT_ID}.
> Each iteration:
>   1. Bash: redis-cli --json pop voice.heard.queue (or read newest line via Monitor of psubscribe).
>   2. Bash: ls -t ipc/feedback/inbox/ | head -1   (process oldest unhandled)
>   3. Bash: tail-n=1 runs/<active>/log.jsonl     (current trial state)
>   4. If a user directive is implied, write a JSON to ipc/harness/inbox/ matching schema X.
>   5. Otherwise ScheduleWakeup with delay tuned to whether the bot is currently in a trial (300–600 s idle, 60 s during a trial).
> Bright lines:
>   - never write to runs/*/episode.h5 or to state/experiments.sqlite
>   - never write skill code (Codex's job)
>   - if you propose a plan change, write it to ipc/harness/inbox as an evt.user_directive
```

ScheduleWakeup re-triggers Claude with the same prompt. The loop is persistent across iterations because Claude Code preserves conversation context.

Cost discipline: the prompt is short; the runtime state lives on disk (Claude re-reads what it needs each iteration); prompt caching makes the prefix free.

### 36.3 Pattern B — event-reactor /loop with Monitor

For low-frequency reaction to bus events (trial completion, safety abort, near-miss):

```sh
# Background tail of interesting events
claude
> Bash run_in_background: true
>   redis-cli psubscribe 'trial.success' 'trial.failure_*' 'safety.abort' 'cord.abort' 'peer.divergence'
> Monitor that background shell.
> On each line:
>   - if event is trial.success: append to ipc/harness/inbox/ a 'consolidate_request' for that trial
>   - if event is safety.abort: classify via Haiku, append a 'triage_request' to ipc/harness/inbox/
>   - if event is peer.divergence: open an issue via gh CLI
```

The Monitor tool delivers each new line as a notification; Claude reacts in real time without busy-looping.

This **replaces the polling loop** I would otherwise have written in Python.

### 36.4 Pattern C — scheduled consolidator routine

For hourly / daily / per-experiment-batch work, use `CronCreate` (or the `/schedule` skill):

```sh
# Run consolidator on whatever experiments finished in the last hour.
CronCreate "0 * * * *" "harness exp consolidate-recent --since 1h"
```

The CLI command itself can either run a deterministic consolidator (Python) or launch a Claude `Agent` call with a templated prompt. I'd lean **Claude Agent** for the consolidation pass (judgment-heavy), **Python** for the bookkeeping.

### 36.5 Pattern D — parallel sub-agents for the 10-agent build

Already implied in §24.3 — single message with 10 `Agent` tool uses, each with `subagent_type: "general-purpose"`, distinct `prompt`, `isolation: "worktree"`. They run in parallel. I get a notification when each completes.

This is the *actual mechanism* for §24's "spawn 10 in parallel" — not aspirational.

### 36.6 Pattern E — interrupting Claude itself

If a Mode H fires while Claude /loop is mid-iteration, we want Claude to *notice* but not *block* the interrupt. The interrupt is handled by the reflexive layer; Claude is informed.

Mechanism:

- The interrupt's `interrupt.fired` event publishes on Redis.
- The /loop Claude has a Monitor on `interrupt.*`.
- On notification, the next /loop iteration starts with that event in its context.
- Claude can then narrate ("Maurice has retreated to safe pose because of a self-collision warning"), ask Codex to open an issue, or update an experiment plan.

Crucially, **Claude is never in the abort path**. The bot stops because of safety envelope + reflexive dispatcher. Claude finds out and reasons about it.

### 36.7 Pattern F — Claude streams its plan

When Claude generates a long plan (50 trials, each with conditions), we can stream the response and start running early trials while later ones are still being generated. The Anthropic SDK supports this.

Concretely: planner emits trials in order; `ExperimentPlan.trials` is a generator. The Trial Runner can pull `next()` while Claude is still emitting. We cap the look-ahead at 2–3 trials to avoid acting on a half-finished plan.

This is an optimization — not critical for v0, but powerful once plans get larger.

### 36.8 Limits and failure modes

| Concern                                  | Mitigation                                                                       |
| ---------------------------------------- | -------------------------------------------------------------------------------- |
| Anthropic rate limit (parallel /loops)   | Per-bot one feedback /loop, one event-reactor /loop. Consolidator/PR are scheduled, not always-on. |
| Context exhaustion in /loop              | Each iteration explicitly compacts state to disk; restarts read state back. The /loop's running context is small. |
| /loop session dies                       | Systemd unit `claude-loop@<name>.service` restarts. State on disk means resume is clean. |
| Wake delay too long during emergency     | Emergencies don't go through /loop. They're reflexive. /loop is informed after the fact. |
| Hidden cost                              | Per-day token cap (already in §18); operator dashboard surfaces spend.           |
| Skill not yet available                  | /loop and /schedule are documented as available skills; if not, fall back to systemd + cron + a Claude one-shot subprocess (see §36.9). |

### 36.9 Fallback if /loop is not viable

If we hit the wall on /loop (rate, context, instability), the fallback is exactly the design we already have in §18 + §29: a Python daemon that opens an Anthropic SDK session per request, uses prompt caching for the system prefix. Slightly more code, no behavioral difference.

We commit to /loop **for development** (fast to iterate), with the daemon as the **production** fallback target. Both speak the same IPC schema, so swapping is one file.

### 36.10 What this changes in the build plan

Stages affected:

- **Stage E (Voice + always-on Claude)** simplifies: instead of writing `feedback_daemon.py` from scratch, write the /loop prompt and a small `feedback_tail.py` that emits to Redis. Acceptance test changes accordingly.
- **Stage B.4–B.5 (planner, consolidator)** keeps the Anthropic SDK path; /loop is added on top during Stage E.
- **Stage G (peer coord)** unchanged; cross-bot still uses MQTT, not Claude.

Spine additions:

- `harness_control/live.py` — helpers: `read_event_line()`, `write_directive(...)`, `compact_state()` — to make /loop prompts short and stateless.
- A documented prompt template `prompts/feedback_loop_v1.md` that gets fed to `/loop`.

### 36.11 The fast LLM is *not* a /loop

To be unambiguous: Ollama runs **not** as a /loop. It's a per-tick HTTP call. /loop is a Claude pattern only. The fast tier remains pure HTTP+Ollama; the strategic tier uses /loop where it helps.

---

---

## 37. Streaming + adaptive planning at low latency

Both LLM tiers stream. We exploit that for **start-executing-while-still-generating** and **cancel-on-event**.

### 37.1 Claude streaming (Anthropic SDK)

```python
from anthropic import Anthropic
client = Anthropic()
with client.messages.stream(
    model=os.environ["HARNESS_CLAUDE_PLANNER_MODEL"],
    max_tokens=8192,
    system=[{"type":"text", "text": SYSTEM, "cache_control":{"type":"ephemeral"}}],
    messages=[{"role":"user","content": prompt}],
    tools=[plan_emit_tool],
) as stream:
    for event in stream:
        if event.type == "content_block_start" and event.content_block.type == "tool_use":
            queue.put_nowait(event.content_block)        # one tool call = one trial
        if event.type == "content_block_delta":
            partial_buffer.append(event.delta)
        if cancel_event.is_set():
            stream.close()                               # abandons remaining tokens
            break
```

Key properties for the harness:

- **Each tool call streams as a unit.** Use a `plan_emit_tool` so each emitted trial is a complete `tool_use` block. Trial Runner pulls from `queue` while Claude is still generating later trials.
- **Cancellation is free.** `stream.close()` ends the call; remaining compute is abandoned. Costs only what was already generated.
- **Prompt caching** on the system prefix → repeated planner runs reuse cached KV. First call is slow; subsequent are fast.
- **Token-time scale.** ~30 tok/s for Opus, ~60 tok/s for Haiku. A 50-trial plan emits all trials in ~30-60 s. The first trial is available in ~2-5 s — Trial Runner can start that fast.

### 37.2 Ollama streaming (fast tier)

```python
import httpx, json
with httpx.stream("POST", f"{OLLAMA}/api/generate",
                  json={"model": FAST, "prompt": prompt, "stream": True,
                        "options": {"num_predict": 128, "temperature": T,
                                    "stop": ["}\n"]}, ) as r:
    buf = ""
    for line in r.iter_lines():
        chunk = json.loads(line)
        buf += chunk["response"]
        if try_parse_complete_action(buf):              # action is a closed JSON object
            yield parsed_action
            buf = ""
        if cancel_event.is_set(): r.close(); break
```

Latency targets on Orin (Qwen 2.5 3B, INT4):

| Output                       | Tokens | Wall time |
| ---------------------------- | ------ | --------- |
| Single Action JSON           | ~30    | ~600 ms unconstrained, **~200 ms with grammar** |
| Action chunk (5 targets)     | ~120   | ~2 s unconstrained, **~500 ms with grammar**    |
| Narration phrase + corrections| ~50  | ~1 s unconstrained, **~300 ms with grammar**    |

### 37.3 Grammar-constrained decoding — the latency win

The biggest single optimization. When the output schema is fixed (it is — Action / Chunk / Narration are pydantic), most token positions have **one valid token** (the JSON keys, the commas, the brackets). The model "decodes" through them at no cost.

Three engines worth wiring in `llm_local.py`:

| Engine                | Where                            | What it does                                                                       |
| --------------------- | -------------------------------- | ---------------------------------------------------------------------------------- |
| Ollama JSON mode      | built-in, just `"format":"json"` | Coarse — guarantees valid JSON, no schema. ~1.5× faster.                          |
| `outlines`            | wraps Ollama or vLLM             | Full pydantic-derived FSM. ~2-5× faster; ~zero invalid outputs.                   |
| `lm-format-enforcer`  | wraps vLLM / HF transformers     | Similar to outlines, broader backend support.                                      |

Recommend: **`outlines` against an Ollama backend** for development simplicity; promote to **vLLM** if we need < 200 ms p99. The harness's `llm_local.py` exposes both behind one interface:

```python
LocalLLM.action_chunk(prompt, schema=ActionChunk, max_tokens=128) -> ActionChunk
```

### 37.4 Cancel-and-resume (the interrupt-aware streaming pattern)

A fast-LLM call always has a `cancel_event` and a `latest_obs_ref`. The pattern:

```
1. Tick fires at T.
2. Spawn LLM call streaming response.
3. As tokens arrive, parse incrementally; first complete chunk is enqueued.
4. If a higher-priority event arrives mid-stream:
     - cancel_event.set() → stream.close()
     - record `llm.cancelled` event with bytes_received
     - reflexive layer holds (already running) until next chunk
5. Tick T+1 starts a new call with refreshed obs.
```

We never queue overlapping LLM calls. **One call in flight per executor, period.** Tick T+1 supersedes T's pending result.

### 37.5 Pipelined planning: trials start before plan completes

Claude emits a 50-trial plan. We don't wait for trial 50 to start trial 1:

```
planner_stream  → queue ──► trial_runner
                              ├─ trial 1 (cond from queue[0])
                              ├─ trial 2 ...
                              └─ trial N — pulled when ready
```

With backpressure: `queue.maxsize = 3`. Claude pauses if the queue is full (we just stop reading the stream; the SDK buffers, then back-pressures). This prevents the planner from racing ahead of execution.

### 37.6 Streaming consolidation (post-trial Claude)

The consolidator emits structured output (`summary.md`, `proposal.diff`, `next_steps.json`) as a sequence of tool calls. Each tool call writes a file immediately; partial output is preserved if Claude is interrupted (user "stop generating, change plan").

### 37.7 Where streaming fits in the harness

| Place                                | Streams?           | Why                                                              |
| ------------------------------------ | ------------------ | ---------------------------------------------------------------- |
| Planner (Claude)                     | yes, per-trial tool calls | trials start ~5 s into a multi-minute plan generation       |
| Consolidator (Claude)                | yes, per-artifact tool calls | survive cancellation; emit summary + diff incrementally     |
| Feedback daemon (Claude /loop)       | yes, optional      | UX: spoken responses start before token complete                 |
| Fast executor (Ollama)               | yes, chunk-level   | first chunk valid in ~200 ms with grammar                        |
| Watcher narrator (Ollama)            | yes, phrase-level  | TTS starts speaking earlier                                      |
| Per-tick action (Ollama)             | yes                | grammar-constrained, sub-200 ms p50                              |

---

## 38. Closed-loop skills — the standard pattern (retry by default)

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

## 39. Hugging Face dataset & model schema

What gets pushed, how it's structured, and how training consumes it.

### 39.1 Per-skill datasets — two repos

**(a) Episodes repo** (raw trajectories + sidecars): `innate-inc/skill-<name>-episodes`

```
README.md                            # auto-generated; describes coverage + revisions
dataset_info.json
splits/
  train/
    metadata.parquet                 # one row per ATTEMPT (incl. failures)
    episodes/
      exp-<id>/<trial>/canonical.h5  # best-attempt trajectory (training-ready)
      exp-<id>/<trial>/attempts/<n>.h5
      exp-<id>/<trial>/attempts/<n>.sidecars.tar.gz
  eval/
    metadata.parquet
    episodes/...
```

`metadata.parquet` columns:

```
exp_id              str
skill               str
skill_version       str        # git sha of innate-os HEAD when written
bot_id              str
trial_slot          int
attempt             int
is_canonical        bool       # the best-attempt the .h5 belongs to
outcome             str        # success | failure_<kind> | timeout
outcome_reason      str|null
strategy            str
duration_s          float
ticks               int
peer_present        bool
peer_bot_id         str|null
peer_narrations     int
fast_llm_residuals  int
plan_id             str
plan_version_count  int        # how many plan versions during this attempt
interrupt_count     int
conditions_json     str        # serialized TrialSpec.conditions
canonical_h5_path   str
sidecars_tar_path   str
created_at          timestamp
hf_revision         str        # the dataset revision when this row was committed
```

**(b) SFT repo** (training-ready (prompt, completion) for the fast LLM): `innate-inc/skill-<name>-sft`

```
README.md
train.parquet
eval.parquet
prompts/
  worker.v1.j2                       # the template used to build the prompt
  watcher.v1.j2
```

`train.parquet` columns:

```
template_id         str        # e.g. "worker.v1"
prompt              str        # the filled prompt
completion          str        # the gold action JSON
weight              float      # higher for refined successes; lower for borderline keepers
source_exp_id       str
source_trial        int
source_attempt      int
source_tick         int
peer_consumed       bool
outcome             str        # success | near_miss
strategy            str
```

### 39.2 Per-bot orchestrator model repo

`innate-inc/orchestrator-<bot>-<skill>-lora` (per-skill LoRA adapters):

```
README.md
adapter_config.json
adapter_model.safetensors
training_run.json                    # config used to train this revision
eval/
  ab_results.json                    # promotion-gate results (§17.4)
```

One HF revision per LoRA. Active revision tracked in `state/active_adapter.json` on each bot.

### 39.3 Push policy

Defaults from `.env`:

- `HARNESS_HF_PUSH=0` → dry-run; harness writes the parquet locally to `runs/<exp>/hf_staging/` but never uploads.
- `HARNESS_HF_PUSH=1` → upload after each experiment batch.
- All visibility = `private` until `HARNESS_HF_VISIBILITY=public` set explicitly.

What's gated:

| Artifact                          | Push when                                              |
| --------------------------------- | ------------------------------------------------------ |
| Episodes (canonical + attempts)   | always at exp end (under `HARNESS_HF_PUSH=1`)          |
| SFT parquet                       | when consolidator marks the exp "publishable" (success-rate threshold met) |
| LoRA adapter                      | when A/B promotion succeeds                            |
| Videos / rosbags                  | only for `is_canonical=true` rows                      |

### 39.4 Local staging

`runs/<exp>/hf_staging/` is the upload directory. Contents are constructed from the trial outputs (no copy — symlink where possible). `harness log push <run_id>` does:

```
1. Validate metadata.parquet against schema (msgspec/pydantic).
2. Compute SHA of every file going up.
3. huggingface_hub.upload_folder(path, repo_id, repo_type, commit_message="exp-…")
4. On success, record hf_revision back into local state/experiments.sqlite.
5. Update the local active_revision pointer.
```

Idempotent: re-running upload with the same exp_id is a no-op (commit message dedup).

### 39.5 Training consumption

Externally (e.g., on RunPod for ACT, or wherever we LoRA-train):

```python
from datasets import load_dataset
d = load_dataset("innate-inc/skill-pick_socks-episodes",
                 split="train",
                 revision="exp-20260516T201030Z")
# Filter to successes for ACT training
successes = d.filter(lambda x: x["outcome"] == "success" and x["is_canonical"])
```

For SFT:

```python
sft = load_dataset("innate-inc/skill-pick_socks-sft", split="train")
# prompt → completion pairs already prepared
```

### 39.6 What stays local (never pushed)

- `state/secrets/` — obvious.
- `state/experiments.sqlite` — local ledger; the parquet *is* the published ledger.
- `runs/<exp>/log.jsonl` — too noisy. Aggregated metrics are in the parquet.
- `ipc/*/archive/` — internal handoff records.
- The full LLM trace for cheap-mode trials (sampled subset published).

---

## 40. Safety policy presets — `minimal` is default

§35's full envelope is appropriate for an industrial arm. For a small experimental bot where banging into things is the point, we use lighter presets. Three named presets, selected by `HARNESS_SAFETY_PRESET`:

### 40.1 `minimal` (default)

Designed for "let it try and fail."

| Check                       | Enforced? | Threshold                                           |
| --------------------------- | --------- | --------------------------------------------------- |
| Hardware E-stop (level 0)   | yes       | always                                              |
| Motor over-current          | yes       | per-driver default (motor will refuse)              |
| Joint **hard** limit        | yes       | URDF hard limits — motors hit endstop, we abort that joint only |
| Joint **soft** limit        | **no**    | not enforced; let the bot explore the envelope edge |
| Predictive self-collision   | **no**    | disabled                                            |
| Ground / floor collision    | **no**    | `HARNESS_SAFETY_FLOOR_Z_M=0.0`                      |
| Cord wrap WARN              | yes (log only) | 4π (720°) — log + TTS warn, do NOT abort       |
| Cord wrap ABORT             | yes       | 8π (1440°) — abort even under `minimal`             |
| Obs stale                   | tolerated to 200 ms | reflexive holds, no Mode H                |
| Peer abort                  | yes       | always honored                                      |
| User abort (voice / e-stop) | yes       | always honored                                      |

Effective behavior: **everything except hardware/cord/peer/user is "let it crash and retry"**. The skill's `failure()` predicate catches it; the runner retries.

### 40.2 `moderate`

Default for normal training. Adds:

- Joint soft limits (5° margin) — abort that joint only.
- Predictive self-collision via fast capsule SDF.
- Ground collision (`SAFETY_FLOOR_Z_M=0.02`).
- Cord wrap WARN at 4π aborts when combined with other risk signals.
- Obs stale tolerance reduced to 50 ms.

### 40.3 `strict`

For demos, public deployments, or when running with users present:

- All `moderate` checks.
- Velocity caps (per-joint qd_max scaled to 50%).
- Acceleration caps (per-joint qdd_max scaled to 30%).
- Pre-trial calibration check (URDF + capsules verified < 24 h old).
- Peer-required mode forces a watcher to be present before any trial.

### 40.4 Where the preset lives

`harness_control/safety_envelope.py` reads `HARNESS_SAFETY_PRESET` once at startup and instantiates one of three concrete envelope classes. Skills can override per-call via `requires.safety = "strict"` if a specific skill needs more (e.g., a skill involving the user's hands).

### 40.5 Updates to §35 interrupt levels

Under `minimal`:

- Level 1 (predictive envelope) collapses into level 4 (system fault) for self-collision and ground checks — they emit `failure_unstable` events instead of Mode H.
- Joint hard-limit hits stay level 1 (the motor itself enforces; we just record).
- Cord wrap WARN downgrades from level-1 to a `warn` log event (no Mode H).
- Cord wrap ABORT stays level 1 (we still don't want to break the wire).

Under `moderate`/`strict`, §35 applies as written.

### 40.6 The "let it fail" toggle

`HARNESS_LET_IT_FAIL=1` is the user-facing knob. When set:

- Reflexive layer downgrades all warn-level interrupts to log-only.
- Skill `failure()` predicates run regardless.
- Trial runner retries up to `HARNESS_SKILL_MAX_ATTEMPTS` regardless.
- Watcher's audible aborts still hit (peer authority preserved).

Set this to 0 in shared spaces.

---

## 41. Setup file map (recap)

After this conversation, `~/.learning-harness/` contains:

| Path                            | Purpose                                                 |
| ------------------------------- | ------------------------------------------------------- |
| `.env.example`                  | Template — every knob documented                        |
| `.env`                          | Local config (gitignored)                               |
| `.gitignore`                    | secrets, runs, ipc, mounts                              |
| `env.sh`                        | sourced by ~/.zshrc — wires PATH and loads `.env`       |
| `bin/harness`                   | CLI dispatcher                                          |
| `lib/`                          | bootstrap (installers, refs, mounts, shell)             |
| `state/secrets/`                | API keys, tokens (gitignored)                           |
| `state/refs.conf`               | innate-docs (and future)                                |
| `state/mounts.conf`             | innate-os                                               |
| `runs/`                         | per-experiment outputs (gitignored)                     |
| `innate-os` → `~/innate-os`     | symlink to your robot OS                                |
| `innate-docs/`                  | managed VCS reference                                   |
| `planning.md`                   | this document                                           |

To start work on Phase 1 from a clean shell:

```sh
source ~/.zshrc                        # picks up env.sh → loads .env
harness status                         # confirms tools, refs, mounts, links
harness refs sync                      # innate-docs at tip
harness mounts link                    # innate-os mounted
# secrets if needed:
echo "$ANTHROPIC_API_KEY" > ~/.learning-harness/state/secrets/anthropic.txt
echo "$HF_TOKEN"          > ~/.learning-harness/state/secrets/hf.txt
```

Now we can write the Spine (§24.1) and spawn the 10 agents.

---

End of plan. Critical paths unchanged: **Spine → Agent 1,2,3 → Agent 9 → Agent 5 → Agent 4/6 → Agent 10 → Phase 2**. New §37 makes the strategic tier preemptable; §38 makes failure-and-retry the default behavior (the skill is the loop); §39 makes episode and SFT data flow to HF cleanly; §40 turns "we don't care about safety" into a named preset, not a free-for-all.


