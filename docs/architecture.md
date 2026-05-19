# Architecture

How the pieces fit. The harness has three concurrent tiers; they talk
on the Redis bus and on ROS2 topics. **No tier drives another** — they
are peers reacting to messages.

A visual companion (mermaid flowchart of the whole system + the
search-pick-place inner loop + the test→refine loop) lives at the
[end of this file](#mermaid-flowcharts).

## The three tiers (concurrent peers, not a pipeline)

```
╔══════════════════════════════════════════════════════════════════════════╗
║ HIGH — cloud agents (Claude Opus, on-demand)                             ║
║ ─────────────────────────────────────────────                            ║
║   high-skill-author ── writes ~/skills/<name>/{SKILL.md, skill.py}       ║
║                        on evt.attempt.failure 5-streak                   ║
║   high-postmortem   ── per-trial summary.md / proposal.md / proposal.diff║
║   high-planner      ── if-no-plan OR ctl.plan.rejected 3-streak          ║
║   mid-corrector     ── ~2 Hz Haiku: ctl.plan.amend from rolling buffer   ║
╚══════════════════════════════════════════════════════════════════════════╝
                ▲                                            │
                │ ctl.trial.stop / evt.attempt.failure       │ ctl.plan.amend
                │ evt.task.progress / ctl.task.complete      │
                │
╔══════════════════════════════════════════════════════════════════════════╗
║ MID — event-driven critics                                               ║
║ ──────────────────────────                                               ║
║   inspect_scene     ── VLM scene critic; long dictated description       ║
║                        + per-detection tracking hints                    ║
║   look_around_inspector ── bridges ctl.look_around.inspect → inspect_scene║
║   vlm_depth_guide   ── EE-stall detector → claude-shim → goal correction ║
║   vlm-labeler       ── YOLO crops → Haiku label                          ║
╚══════════════════════════════════════════════════════════════════════════╝
                ▲                                            │
                │ ctl.look_around.inspect                    │ ctl.look_around.target
                │ ctl.trial.start  / ctl.trial.stop          │ ctl.goal.override
                │ obs.vision.*                               │ evt.scene.*
                │                                            ▼
╔══════════════════════════════════════════════════════════════════════════╗
║ LOW — continuous services (long-running peers on the bus)                ║
║ ───────────────────────────────────────────────────────                  ║
║                                                                          ║
║   bt-runner          ticks learning-harness/root.json at 10 Hz           ║
║   low-ingest         psubscribe("*") → routes.yaml dispatch              ║
║   log-stream         writes runs/<trial>/ JSONL + episode.h5             ║
║   narrator           subscribes evt.log → /brain/tts                     ║
║   voice_router       STT (/brain/chat_in) → ctl.voice.{task,command}     ║
║   sysmon             liveness watchdog                                   ║
║   task_supervisor    color-cycle state machine; ctl.task.complete        ║
║   goal_router        ctl.goal.override+ctl.task.set → /arm_goal, prompt  ║
║   base_explore       ctl.base_explore.set → /cmd_vel (slew-limited)      ║
║   bt-author serve    ctl.bt-author.request → RFC-6902 patch (v2: Claude) ║
║                                                                          ║
║   ROS-side (maurice_bringup launch — single source for hardware):        ║
║     maurice_arm node, cameras, sampling_controller (MPPI), obs_bridge,   ║
║     seg_localize_track (YOLO3D), task_filter_node, cloud bridges         ║
╚══════════════════════════════════════════════════════════════════════════╝
                ▲                                            │
                │ obs.*, /mars/arm/state                     │ /arm_goal, /cmd_vel,
                │                                            │ /mars/arm/goto_js_v2
                │                                            ▼
                                   ─── the robot ───
```

Every tier is a peer on the bus. The "arrows" above name *which channels
each tier emits and subscribes to* — the same channel
(e.g. `ctl.task.complete`) appears on both sides because tier-1
(`task_supervisor`) emits it and tier-3 reads it from a rolling buffer.

## Tier rules

**HIGH** — invoked on threshold events, not every tick:

- `if-no-plan: high-planner` fires when `ctl.trial.start` arrives and
  `runs/plans/<exp>.json` is empty.
- `on-streak: {count: 5, target: high-skill-author}` fires after 5
  consecutive `evt.attempt.failure` events.
- `on-streak: {count: 3, target: high-planner}` fires after 3
  consecutive `ctl.plan.rejected`.
- `high-postmortem` fires on every `ctl.trial.stop`.

Cost-aware: long context windows, slow latency, expensive. Outputs are
*artifacts* (TrialSpec, proposal.md, new skill files).

**MID** — runs every tick of every active trial:

- `mid-corrector` subscribes to `ctl.agent.mid-corrector.buffer`
  (filled by low-ingest with the rolling `obs.*` / `evt.log` window).
- ~2 Hz tick: snapshot the buffer, dispatch a Haiku call in a worker
  thread, drop the previous call if it hasn't finished.
- Forced tool use: must call `propose_amend` (publishes
  `ctl.plan.amend`) or `skip_tick` (no-op).
- System prompt + tool definitions are cached via `cache_control:
  ephemeral`.

**LOW** — sub-millisecond, no LLM:

- Single source of truth for the bus: `contracts/routes.yaml`.
  `low-ingest` reads it and dispatches every message.
- Three target modes: `in_process`, `in_thread`, `subprocess`.
- `log-stream` owns `runs/<trial>/` — only `bag-recorder` (adds `bag/`)
  and the janitor (markers + `index.json`) also write there.

## Agents inventory (`~/agents/<name>/`)

```
~/agents/<name>/
├── AGENT.md           # frontmatter + role + invocation contract
├── agent.py           # single-file entry point (Anthropic SDK)
├── prompts/           # system / tool-use prompts (markdown)
├── tools/             # tool input_schema JSON
├── success/, failure/ # exemplars
```

| Agent | Tier | Status | Backend | When |
|---|---|---|---|---|
| `high-planner` | HIGH | real | Claude Opus 4.7 | if-no-plan / 3-streak ctl.plan.rejected |
| `high-postmortem` | HIGH | real | Claude Opus 4.7 | every ctl.trial.stop |
| `high-skill-author` | HIGH | **stub** | (Phase B: Opus) | 5-streak evt.attempt.failure |
| `mid-corrector` | MID | real | Haiku 4.5 | continuous, ~2 Hz |
| `mid-skill-tester` | MID | real (subprocess) | none | reads plan JSON; publishes lifecycle |

`high-postmortem` produces three artifacts in one Claude call via three
sequential tool calls: `summarize` (writes `summary.md`), `propose`
(writes `proposal.md`), `diff` (writes `proposal.diff`). A fourth tool
`propose_tree_edit` is available for BT-aware edits — emits a JSON Patch
instead of a code diff.

## Skills inventory (`~/skills/<name>/`)

```
~/skills/<name>/
├── SKILL.md           # frontmatter + Success/Failure/Metrics contract
├── skill.py           # single-file entry point
├── success/, failure/ # exemplars
```

Per-skill status:

| Skill | Tier | Status | Invoked by |
|---|---|---|---|
| `bt-runner` | LOW | real | `harness start`, `harness bt run`, or as a `skill` leaf |
| `bt-author` | LOW | **v2 — Claude via shim** | bus request on `ctl.bt-author.request` |
| `low-ingest` | LOW | real | The "ingest-daemon" leaf in `root.json` |
| `low-executor` | LOW | partial (validator real, ROS bridge stubbed) | low-ingest in_process on `ctl.plan.amend` |
| `log-stream` | LOW | real | low-ingest in_process on `obs/act/evt/ctl.trial/ctl.plan.*` |
| `bag-recorder` | LOW | real | low-ingest in_thread on `ctl.trial.{start,stop}` |
| `episode-close` | LOW | real | low-ingest in_thread on `ctl.trial.stop` |
| `narrator` | LOW | real | subscribes `evt.log` → `/brain/tts` |
| `voice_router` | LOW | real | STT bridge — `/brain/chat_in` → `ctl.voice.*` |
| `sysmon` | LOW | real | continuous; resurrects dying services |
| `task_supervisor` | LOW | real | continuous; emits `ctl.task.{set,complete}` + `evt.task.progress` |
| `goal_router` | LOW | real | bus ↔ `/arm_goal` |
| `base_explore` | LOW | real | continuous; `ctl.base_explore.set` |
| `vlm_depth_guide` | LOW | real | stall detector → claude-shim → `ctl.goal.override` |
| `vlm-labeler` | LOW | real | drains `datasets/yolo-queue/` → Haiku 4.5 |
| `inspect_scene` | LOW | real | scene critic; publishes `evt.scene.*` + `ctl.look_around.target` |
| `look_around_inspector` | LOW | real | bridges `ctl.look_around.inspect` → `inspect_scene` |
| `boot_announce` | LOW | real | one-shot at boot |
| `data-harvester` | LOW | real | hourly harvest leaf |
| `come_here`, `follow_me`, `watch_human_demo` | LOW | real | voice commands |
| `systems_check`, `stuck_recovery`, `reset`, `observe` | LOW | real | one-shot diagnostics / primitives |
| `pick_block` | LOW | legacy | direct skill leaf (prefer sampling_controller) |
| `arm_move_to_xyz` | LOW | real | innate-os primitive wrapper |
| `online-planner` | LOW | twist only | `harness plan online` |

## Orchestration tree (`learning-harness/root.json`)

py_trees engine; JSON-authored; LLM-editable.

```
root (sequence)
├── evt.root.start                       # marker
├── boot-announce                        # speaks the verbal banner
├── ground-state                         # subtree: observe-once
├── first-task-or-fallback (selector)
│   ├── bus_wait ctl.voice.task          # wait for operator
│   └── always_success (autonomous fallback after 60s)
├── orchestrate-and-loop (parallel, success_on_all)
│   ├── service_check  low-ingest
│   ├── subtree        trial-loop
│   ├── subtree        janitor
│   └── subtree        harvest
└── evt.root.done
```

### Trial-loop (v6-explore-first)

```
retry(n=3):
  sequence:
    bus_emit ctl.trial.start   ── log-stream + bag-recorder + (if-no-plan: high-planner)
    bus_emit ctl.trial.go
    retry(n=8):
      subtree per_attempt_v2.json
    bus_emit ctl.trial.stop    ── log-stream finalize + bag SIGINT + high-postmortem + episode-close
```

### per_attempt (v1)

1. `inspect_world` (reset + observe)
2. `bus_emit ctl.task.set`
3. `bus_wait ctl.task.complete` (with timeout)
4. `inspect_scene` — verify
5. announce result on `evt.log`
6. `bus_wait ctl.voice.feedback` — silence → retry

### per_attempt_v2 (explore-while-planning)

1. `parallel(success_on_all)`: emit `ctl.base_explore.set {mode:search}`
   in parallel with `prompt_refine` (OE seed-1)
2. `plan_synth` (OE seed-2) → fuses refined prompt + obs telemetry →
   publishes `ctl.task.plan` + normalized `ctl.task.set`
3. emit `ctl.base_explore.set {mode:off}` to stop spin
4. `bus_wait ctl.task.complete`
5. `inspect_scene` verify
6. `bus_wait evt.postmortem.complete` (300 ticks fallback to
   always_success)
7. `bus_wait ctl.voice.feedback` (silence → retry)

### find_pick_place_search (search-style, generic)

The post-pivot generic search loop — no hardcoded color, basket coords,
or counts. Inspect_scene picks target each VLM tick; sampling_controller
owns motion.

```
sequence:
  reset
  initial inspect_scene
  parallel (success_on_one):
    slow-vlm-tick: retry n=60 [wait_seconds 6.0 → inspect_scene]
    bus_wait ctl.task.complete (timeout 6000 ticks)
  verify inspect_scene
  evt.task.done
```

**The BT does NOT call blocking pick/arm skill leaves.** It signals
small bus messages and `bus_wait`s on the continuous planner's response.

### Where to put trial-specific work

Trial behavior lives in the continuous services — to change how a trial
runs, edit the service, not the BT:

- Different focus color/shape → `ctl.task.set` payload
- Different completion semantics → `task_supervisor`
- Different stuck-recovery → `vlm_depth_guide`
- Different approach trajectory → `sampling_controller` (MPPI knobs)
- Different perception focus → `task_filter_node` or `inspect_scene`

The BT is the simple, schema-validated, LLM-editable signaler.

## The bus

Redis pub/sub. Channel namespaces:

| Glob | Owners | Volume |
|---|---|---|
| `obs.*` | obs_bridge publishes; log-stream + mid-corrector subscribe | high (50 Hz proprio, 30 Hz vision) |
| `act.*` | skills publish; low-executor forwards to ROS | medium (10–50 Hz) |
| `evt.log` | every component | medium |
| `evt.scene.*` | inspect_scene publishes (description, layout, objects, detections, verdict) | bursty |
| `evt.annotate` | LLM agents publish CoT chunks; log-stream subscribes | bursty |
| `ctl.task.{set,refined,plan,complete}` | task_supervisor + plan_synth + BT | low |
| `ctl.goal.override` | vlm_depth_guide / inspect_scene / BT → goal_router | low |
| `ctl.look_around.{inspect,target}` | sampling_controller ↔ look_around_inspector ↔ inspect_scene | low |
| `ctl.voice.{task,command,feedback}` | voice_router → BT + skills | low |
| `ctl.trial.{start,go,stop,result}` | BT emits; multiple subscribe | low |
| `ctl.plan.{amend,applied,rejected,current}` | mid → low-executor | low |
| `ctl.bt-author.{request,reply}` | BT/refine ↔ bt-author | low |
| `ctl.agent.<name>.{buffer,invoke}` | low-ingest fills; agents drain | medium |
| `swarm.narration.{text,numeric}` | every skill/agent via `harness.narration.Narration` | bursty |

See `contracts/channels.yaml` for the authoritative shape.

### `<channel>:last` cache convention

Redis pubsub is fire-and-forget. To make late subscribers race-resilient,
the harness mirrors decision channels onto a string key
`<channel>:last`: `r.set("<channel>:last", payload_json, ex=600)`
immediately after `r.publish(channel, payload_json)`. Subscribers
consult the cached value *first*, then optionally subscribe for late
updates. Channels currently caching: `ctl.voice.task`,
`ctl.voice.command`, `ctl.task.set`, `ctl.task.refined`,
`ctl.task.plan`, per-camera `obs.vision.*`.

## Data flow per trial

```
1. trial-loop emits ctl.trial.start
   → log-stream opens runs/exp-<id>/trials/<id>/
   → bag-recorder spawns `ros2 bag record` → runs/.../bag/
   → if-no-plan: spawn high-planner

2. bt-runner ticks per-attempt subtree
   → ctl.task.set / ctl.goal.override drive the continuous planner
   → sampling_controller (MPPI) → /arm_goal → /mars/arm/goto_js_v2
   → log-stream writes JSONL + episode.h5

3. mid-corrector ticks at 2 Hz alongside
   → reads buffer, may emit ctl.plan.amend
   → low-executor validates + writes params

4. trial-loop emits ctl.trial.stop
   → log-stream finalizes sidecars + episode.h5
   → bag-recorder SIGINT → wait for metadata.yaml → write bag.READY
   → high-postmortem writes summary.md / proposal.md / proposal.diff
   → episode-close writes index.json, narrates push.deferred

5. (Hours later) janitor tick fires
   → scans runs/ for trial dirs older than min_age_s
   → Phase 1: upload_folder() → .hf_pushed
   → Phase 2: list_repo_files() confirms → .hf_verified
   → Phase 3: deletes bag/ + h5 (failures) + truncates jsonl > 1MB → .pruned
   → index.json refreshed after each phase
```

## What lives where on disk

```
~/.learning-harness/
├── bin/                   # harness, claude-shim, hf_push.py, test-cycle
├── cmd/{install,learn,refs,stack}/   # subcommand dispatchers
├── contracts/             # bus schemas + YAML (events, routes, channels, bt, policy)
├── docs/                  # these 6 docs
├── env.sh, setup.sh, pyproject.toml, uv.lock, README.md, CLAUDE.md
├── learning-harness/      # JSON behavior tree definitions
│   ├── root.json, smoke-root.json
│   ├── subtrees/{trial-loop, per_attempt, find_pick_place_search,
│   │             janitor, harvest, ...}.json
│   └── meta/refine.json   # request-a-refine sample tree
├── oe-skills/{plan, stuck, task_plan_synth, task_prompt_refine}/
├── pylib/harness/         # bt_compile, trial_index, narration, validators, ...
├── runs/                  # per-trial output (owned by log-stream)
├── shlib/{common.sh, shell.sh}
├── state/{agents, logs, secrets, snapshots, arm_explore, inspect_scene, ...}
└── vendor/{openevolve, act, graspgen, ...}

~/skills/                  # per-bot-color git repo (low-tier skills)
~/agents/                  # per-bot-color git repo (HIGH/MID agents)
~/innate-os/               # robot OS — frozen primitives, ros2_ws/
```

## Conventions

### Single boot path

`systemd ros-app.service` → `innate-os/scripts/launch_ros_in_tmux.sh` →
`harness up`. Nothing else owns hardware. The legacy tmux mosaic of
individual `ros2 launch` commands is preserved as `_legacy_tmux_bringup.sh`
and only invoked with `LEGACY_TMUX_BRINGUP=1`. **Never restore the
parallel boot path.**

### Single ROS launch

`maurice_bringup.launch.py` brings up every robot-side ROS node. Pass
`with_<x>:=false` to suppress any branch. **Never launch the same node
a second time outside this launch.**

### Logging — `harness.bus_log`

```python
from harness.bus_log import get_logger
log = get_logger("my_skill")
log.info("heartbeat", mode="off")
log.warn("redis_unreachable", host="127.0.0.1:6379")
log.error("rclpy_init_failed", error=str(exc))
```

Every print/warn/error becomes a JSON line on stdout (tails into
`state/logs/stack/continuous-<skill>.log`) AND a publish on `evt.log`
so `narrator` picks it up. Level=error bypasses the cooldown.

For stdlib `logging` callers (cloud-side ROS nodes), call
`install_logging_bridge("agent_name")` once at startup.

### Voice protocol

Three Redis channels, fixed verb vocabularies:

| Channel | Payload | Use |
|---|---|---|
| `ctl.voice.command` | `{action: pause\|stop\|resume\|replan\|status\|come_here\|follow_me\|wake}` | Operator verbs. `wake` = "hey bot". |
| `ctl.voice.task` | `{prompt: "<free-form>"}` | Verbal task. `task_supervisor` mirrors to `ctl.task.set`. |
| `ctl.voice.feedback` | `{verdict: retry\|next\|success\|abandon\|adjust, detail}` | Post-attempt feedback. Silence → retry. |

Wake word is **"hey bot"**. brain_client STT publishes `{action: wake}`
on detection.

### Failure checks via `inspect_scene`

**Every skill's "did I fail?" check must call `inspect_scene`** to
verify the failure rather than trusting its own success criteria.
`inspect_scene` is the independent VLM-backed critic — the single
source of truth on task outcomes.

```python
from harness.verify import verify_outcome

verdict = verify_outcome(
    task="operator present in frame",
    claimed_outcome="arrived",
    mode="scene",  # scene | pickup | track
)
if not verdict["verified"]:
    log.warn("self_report_overridden", reason=verdict.get("reason"))
    return 4
```

Migrated: `come_here`, `follow_me`, `watch_human_demo`. Still to
migrate: `arm_move_to_xyz`, `pick_block`.

### Prompt refinement

Every starting verbal prompt is refined/expanded by the
`task_prompt_refine` OE project before the BT executes it. The wrapper
skill `prompt_refine` clones the project per-invocation, runs 2 OE
iterations against the Claude shim, publishes `ctl.task.refined`.

### Default personality

The narrator speaks as **J-3SO** — blunt, sarcastic, calculates odds.
Documented in `narrator/skill.py:SYSTEM_PROMPT`. The brain_client's own
active directive may differ; the narrator owns the harness voice on
`/brain/tts`.

### Service-check leaves, not skill leaves, for daemons

Anything that should run forever lives under `harness up` continuous
services. The BT uses `service_check` leaves to assert they're alive;
it does NOT spawn them via `skill` leaves. The schema clamps `skill`
leaf `timeout_s` to 600s for this reason.

### Redis is required

The whole bus depends on Redis. `docker-compose.redis.yml` lives at
`innate-os/docker-compose.redis.yml` and is brought up by `harness up
redis`. With Redis down, every skill except `maurice_bringup` exits
FATAL within ~5s. `harness up` waits up to `HARNESS_REDIS_WAIT_S`
(default 90s) for a ping.

## What's stubbed today

| Component | Real or stub? |
|---|---|
| `high-skill-author` | **stub** — logs invocations; Phase B writes real skills |
| `bt-author` | **v2** — Claude shim call live; `HARNESS_BT_AUTHOR_STUB=1` for offline test |
| `low-executor` ROS bridge | validates PlanAmend; doesn't republish act.cmd to ROS yet |
| `data-harvester hf` mode | lists peer repos; pull+extract is v2 |
| `data-harvester local` | real, but needs a real bag to validate rosbag2_py extraction |
| `online-planner` | twist (base) real; joint/cart stubbed pending obs_bridge arm-action bridging |
| `LeRobot dataset builder` | not yet written |
| Everything else | real |

## Cloud endpoints

| Endpoint | Used by | Notes |
|---|---|---|
| `claude-shim` (`127.0.0.1:11435`) | vlm_depth_guide, vlm-labeler, bt-author v2, OE | OpenAI-API frontend over local `claude` CLI; no API key needed |
| `wss://nav-v1.innate.bot` | uninavid_node | Innate UniNavid VLM — base-nav action commands |
| `wss://agent-v1.innate.bot` | brain_client | Innate Brain — skill-call agent |
| `wss://auth-v1.innate.bot` | auth_client | Token issuer; reads `INNATE_SERVICE_KEY` |
| `wss://api.openai.com/v1/realtime` | input_manager_node | OpenAI Realtime STT only (no vision) |
| Anthropic API (direct) | high-postmortem, high-skill-author, high-planner | Uses `ANTHROPIC_API_KEY` |

See the [Mermaid flowcharts](#mermaid-flowcharts) section below for the visual.

---

# Mermaid flowcharts

Renders in any Mermaid-aware viewer (GitHub, Foxglove notebooks,
Obsidian, VS Code Markdown preview).

## End-to-end system

```mermaid
flowchart TB
    %% ────────────── Operator input ──────────────
    subgraph OPERATOR[" "]
        direction LR
        OP_MIC["mic /brain/chat_in"]
        OP_CLI["harness CLI"]
    end

    OP_MIC -- STT --> OAI[(OpenAI Realtime<br/>wss api.openai.com)]
    OAI -- text --> VR
    OP_CLI --> BTR

    %% ────────────── LOW tier (continuous services) ──────────────
    subgraph LOW["LOW tier — continuous services (bus + control)"]
        direction TB
        REDIS[(redis bus<br/>harness-redis container)]
        VR[voice_router<br/>STT → ctl.voice.*]
        LI[low-ingest<br/>psubscribe * → route<br/>contracts/routes.yaml]
        LS[log-stream<br/>writes runs/&lt;trial&gt;/*.jsonl]
        NAR[narrator<br/>evt.log → /brain/tts]
        SYS[sysmon<br/>liveness watchdog]
        BTR[bt-runner<br/>ticks learning-harness/root.json]
        TS[task_supervisor<br/>focus FSM<br/>publishes ctl.goal.override]
        GR[goal_router<br/>ctl.goal.override → /arm_goal]
        BE[base_explore<br/>ctl.base_explore.set]
        BA[bt-author serve<br/>ctl.bt-author.request → patch<br/>v1 stub today]
    end

    VR -- ctl.voice.task/command --> REDIS
    LI <--> REDIS
    LS -- subscribes obs/act/evt/ctl.* --> REDIS
    BTR -- ctl.trial.* + bus_emit/wait --> REDIS
    NAR -- subscribes evt.log --> REDIS
    TS <--> REDIS
    GR -- subscribes ctl.goal.override --> REDIS
    BE <--> REDIS

    %% ────────────── ROS-side (maurice_bringup launch) ──────────────
    subgraph ROS["ROS 2 — maurice_bringup launch group"]
        direction TB
        ARM[maurice_arm node<br/>Dynamixel driver + IK]
        SLT[seg_localize_track_node<br/>YOLO + 3D detect]
        CAMS[main_camera / stereo / wrist cams]
        SC["sampling_controller<br/>online MPPI planner<br/>IDLE → LOOK_AROUND → APPROACH<br/>→ DESCEND → GRASP → LIFT → PLACE"]
        OB[obs_bridge<br/>ROS topics → Redis obs.*]
        TFN[task_filter_node]
    end

    GR -- /arm_goal PoseStamped --> SC
    SC -- /mars/arm/goto_js_v2 service --> ARM
    SLT -- /perception/left/detections_3d --> SC
    SLT -- /perception/left/detections_3d --> TS
    CAMS --> SLT
    CAMS --> OB
    ARM -- /mars/arm/state --> OB
    OB -- obs.proprio + obs.image.* + obs.vision.* --> REDIS

    %% ────────────── MID tier ──────────────
    subgraph MID["MID tier — event-driven critics"]
        direction TB
        IS["inspect_scene<br/>VLM scene critic<br/>publishes evt.scene.*<br/>+ ctl.look_around.target"]
        LAI[look_around_inspector<br/>ctl.look_around.inspect → IS]
        VDG[vlm_depth_guide<br/>stuck-detect → claude-shim<br/>publishes ctl.goal.override]
        VL[vlm-labeler<br/>YOLO crops → Claude Haiku]
        MC[mid-corrector<br/>haiku PlanAmend proposals]
    end

    REDIS -- ctl.look_around.inspect --> LAI
    LAI -- spawn subprocess --> IS
    IS -- evt.scene.description / layout / target --> REDIS
    REDIS -- ctl.look_around.target --> SC
    VDG -- ctl.goal.override --> REDIS

    %% ────────────── HIGH tier (cloud agents) ──────────────
    subgraph HIGH["HIGH tier — cloud agents (subprocess spawn)"]
        direction TB
        HP["high-postmortem<br/>on ctl.trial.stop<br/>writes summary.md /<br/>proposal.md / proposal.diff"]
        HSA[high-skill-author<br/>5× failure → new skill]
        HPL[high-planner<br/>plan rejected 3× → replan]
    end

    %% ────────────── Cloud endpoints ──────────────
    subgraph CLOUD["Remote cloud"]
        direction LR
        SHIM[claude-shim<br/>127.0.0.1:11435<br/>OpenAI-API → Claude CLI]
        CLA[(Anthropic Claude<br/>via CLI auth)]
        BRAIN[(Innate Brain<br/>wss agent-v1.innate.bot)]
        UNI[(Innate UniNavid<br/>wss nav-v1.innate.bot)]
    end

    IS -- /brain/chat_in → /brain/chat_out --> BRAIN
    VDG -- HTTP /v1/chat/completions --> SHIM
    VL -- HTTP --> SHIM
    BA -. v2 will call .-> SHIM
    HP -- direct API --> CLA
    HSA -- direct API --> CLA
    HPL -- direct API --> CLA
    SHIM --> CLA
    CAMS -. when uninavid_node leased .-> UNI

    %% ────────────── Trial lifecycle + refine loop ──────────────
    subgraph TRIAL["Trial lifecycle"]
        direction TB
        TS_START[ctl.trial.start]
        TS_STOP[ctl.trial.stop]
        EC[episode-close<br/>bundle to HuggingFace]
        HF[(HuggingFace dataset<br/>per-trial bundles)]
        TDIR[/runs/&lt;trial_id&gt;//<br/>9-file canonical layout/]
    end

    BTR -- bus_emit --> TS_START
    BTR -- bus_emit --> TS_STOP
    TS_START --> LS
    LS --> TDIR
    TS_STOP --> HP
    TS_STOP --> EC
    HP -- writes into trial dir --> TDIR
    EC --> HF

    %% ────────────── Refine loop (partially closed) ──────────────
    TDIR -. proposal.diff .-> BA
    BA -. ctl.bt-author.reply .-> BTR
    BTR -. harness bt apply-patch .-> NEXTTREE[/proposed/&lt;tree&gt;.next.json/]
    NEXTTREE -. human promote .-> BTR

    %% ────────────── Skill / agent storage ──────────────
    subgraph STORE["Skill + agent storage (out-of-tree)"]
        direction LR
        SKILLS[~/skills/&lt;name&gt;/<br/>marswhite-skills git]
        AGENTS[~/agents/&lt;name&gt;/<br/>marswhite-agents git]
    end
    STORE -. symlinked into .-> CLAUDEHOME[~/.claude/skills<br/>~/.claude/agents]

    classDef cloud fill:#fff7e6,stroke:#d4a017,color:#222
    classDef ros fill:#e8f0fe,stroke:#1a73e8,color:#222
    classDef low fill:#e6f4ea,stroke:#137333,color:#222
    classDef mid fill:#fce8e6,stroke:#c5221f,color:#222
    classDef high fill:#f3e8fd,stroke:#7e23b8,color:#222
    classDef trial fill:#f1f3f4,stroke:#5f6368,color:#222
    class CLOUD,SHIM,CLA,BRAIN,UNI,OAI cloud
    class ROS,ARM,SLT,CAMS,SC,OB,TFN ros
    class LOW,REDIS,VR,LI,LS,NAR,SYS,BTR,TS,GR,BE,BA low
    class MID,IS,LAI,VDG,VL,MC mid
    class HIGH,HP,HSA,HPL high
    class TRIAL,TS_START,TS_STOP,EC,HF,TDIR trial
```

## Search-pick-place inner loop (BT view)

The new `subtrees/find_pick_place_search.json` exercises the architecture
above. Inspect_scene drives target choice; sampling_controller owns motion.

```mermaid
flowchart LR
    A[ctl.task.set or<br/>ctl.voice.task] --> B[reset]
    B --> C["initial inspect_scene<br/>VLM picks target,<br/>publishes ctl.look_around.target xyz"]
    C --> D{parallel — success_on_one}

    subgraph SLOW["slow VLM tick (≈6 s)"]
        S1[wait_seconds 6.0] --> S2[inspect_scene<br/>re-pick / re-validate target]
        S2 --> S1
    end

    subgraph FAST["fast MPPI loop (10 Hz)"]
        F1[sampling_controller<br/>APPROACH → DESCEND →<br/>GRASP → LIFT → PLACE]
        F1 --> F2[task_supervisor<br/>emits ctl.task.complete]
    end

    D --> SLOW
    D --> FAST
    FAST --> E[bus_wait ctl.task.complete]
    E --> F[verify inspect_scene]
    F --> G[evt.task.done]

    classDef slow fill:#fff7e6,stroke:#d4a017,color:#222
    classDef fast fill:#e6f4ea,stroke:#137333,color:#222
    class SLOW,S1,S2 slow
    class FAST,F1,F2 fast
```

## Test → trial → refine → improve loop status

```mermaid
flowchart LR
    T[bt-runner ticks tree] --> TR[ctl.trial.start/stop]
    TR --> LSx[log-stream<br/>writes runs/&lt;id&gt;/]
    TR --> HPx[high-postmortem<br/>writes proposal.diff]
    LSx --> EPC[episode-close<br/>push to HF]
    HPx -. manual today .-> BAx[bt-author serve]
    BAx -. v1 stub returns [] .-> APPLY[harness bt apply-patch]
    APPLY -. human promote .-> NEXT[next tree]
    NEXT --> T

    classDef closed fill:#e6f4ea,stroke:#137333,color:#222
    classDef open fill:#fce8e6,stroke:#c5221f,color:#222
    class T,TR,LSx,HPx,EPC closed
    class BAx,APPLY,NEXT open
```

Green = closed and automatic. Red = open (manual or stub).

**Two changes close the loop:**
1. Replace `bt-author._propose_patch` v1 stub with a Claude shim call.
2. Add a one-line bridge in `high-postmortem` (or `episode-close`) that
   publishes `ctl.bt-author.request` with the proposal.diff goal.
