# 1. Goal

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

