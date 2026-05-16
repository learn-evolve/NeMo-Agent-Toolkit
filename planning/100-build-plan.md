# 14. Implementation milestones (superseded — see §22 for the multi-stage build plan)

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

