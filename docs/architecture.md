# Architecture

## Purpose

`/home/jetson1/.learning-harness` turns operator goals and robot telemetry into
behavior-tree trials, structured logs, OpenEvolve refinement runs, and
candidate patches. It is the learning and orchestration layer. The robot brain
and ROS application remain in `/home/jetson1/innate-os`.

The important boundary is:

```text
learning-harness      -> Redis contracts, BTs, OE, tests, logs, generated plans
/home/jetson1/skills  -> executable skill daemons and one-shot skills
/home/jetson1/agents  -> high/mid reasoning agents
innate-os             -> ROS graph, robot drivers, sensors, brain primitives
```

The harness references those paths through environment variables, not by
cloning or mounting `innate-os` inside the harness tree.

## Runtime Layers

### CLI Layer

`bin/harness` is a thin dispatcher. Important subcommands:

| Command | Role |
| --- | --- |
| `harness status` | Show stack component state |
| `harness up` | Start Redis, LLM shim, Codex tmux, logs, and safe continuous services |
| `harness up --with-motion` | Include motion-capable services and BT runner |
| `harness down` | Stop supervised stack components |
| `harness bt ...` | Dispatch to `/home/jetson1/skills/behavior-tree-runner/skill.py` |
| `harness oe ...` | Run OpenEvolve projects under `oe/` |
| `harness observe` | Snapshot selected Redis/robot observation channels |
| `harness test-cycle` | Smoke-test skills/agents and imports |

### Bus Layer

Redis is the integration bus. Most services use Redis directly, usually via
`redis.Redis.from_url(HARNESS_REDIS_URL)`. There is no central Python bus
abstraction.

Common channel families:

- `ctl.*`: commands and lifecycle, such as `ctl.task.set`,
  `ctl.trial.start`, `ctl.trial.stop`, `ctl.voice.task`.
- `evt.*`: observations about the run, failures, narration mirror, and
  annotations.
- `obs.*`: proprioception, images, and bridged robot observations.
- `act.*`: low-level action commands where the bridge supports them.
- `swarm.narration.*`: text and numeric narration streams.

### ROS/Brain Layer

The brain path is direct:

```sh
INNATE_OS_ROOT=/home/jetson1/innate-os
INNATE_OS_DIR=/home/jetson1/innate-os
```

`innate-os` owns ROS packages, sensors, robot drivers, and cloud/brain
bridges. The harness consumes that ROS surface mainly through `obs_bridge`,
Redis channels, and ROS launch commands in `cmd/stack/up.sh`.

### Reasoning Layer

The current default reasoning path is:

```text
OpenEvolve / agents / compatible clients
        -> http://127.0.0.1:11435/v1
        -> llm-shim
        -> selected backend
```

`llm-shim` supports both OpenAI Chat Completions and Anthropic Messages API
shapes. It takes the default model from `LLM_SHIM_MODEL` or
`HARNESS_REASONING_MODEL`. With `LLM_SHIM_BACKEND=codex` it invokes the local
Codex CLI. With `LLM_SHIM_BACKEND=openai` or `anthropic`, it passes through to
`LLM_SHIM_BASE_URL` using `LLM_SHIM_API_KEY`.

## Stack Bringup

`harness up` is intentionally conservative. It starts Redis, the LLM shim,
the persistent Codex tmux session, the aggregate log monitor, Foxglove when ROS
is available, and safe listen/log continuous services.

Motion-capable services are listed in `MOTION_CONTINUOUS_SERVICES` inside
`cmd/stack/up.sh`. They are skipped unless:

```sh
harness up --with-motion
```

This keeps a normal boot from accidentally starting task execution, base
search, arm routing, or the root BT.

## Continuous Services

The continuous service table lives in `cmd/stack/up.sh`. Important entries:

| Service | Role |
| --- | --- |
| `sysmon` | Supervision/restart support |
| `low-ingest` | Redis fan-out and route handling |
| `voice_router` | `/brain/chat_in` to `ctl.voice.*` |
| `narrator` | Optional speech/narration |
| `maurice_sensors` | Sensor-only ROS bringup |
| `maurice_bringup` | Full ROS robot bringup, motion-capable |
| `brain_harness_bridge` | Brain-owned Redis-to-ROS task and goal facade |
| `task_supervisor` | Progress and completion events |
| `base_explore` | Leased base search/tracking |
| `vlm_depth_guide` | VLM/depth correction hints |
| `preset_executor` | Arm focus preset execution |
| `arm_mux` | Arm command contribution telemetry/mux support |
| `bt-author` | BT patch proposal responder |
| `behavior-tree-runner` | Root BT runtime |

Most of these live under `/home/jetson1/skills`, not in this repository.

## Behavior Trees

BT assets are JSON under `trees/`. They validate against
`contracts/bt.schema.json` and compile through `pylib/harness/bt_compile.py`
or the external `behavior-tree-runner` skill.

The production pattern is event-driven:

```text
bus_emit ctl.task.set
bus_emit ctl.trial.start/go
bus_wait ctl.task.complete
bus_emit ctl.trial.stop
```

Long-running robot work belongs to continuous services and skills. The BT
signals intent and waits for contract events.

## Data and Feedback Loop

Trials write structured artifacts under `runs/`. The expected loop is:

1. Operator or agent sets a task.
2. BT publishes lifecycle and task channels.
3. Continuous services act and emit progress/completion/failure events.
4. `log-stream`, `episode-close`, and related skills write trial artifacts.
5. High-level agents or OE projects inspect failures and produce plans,
   patches, or proposed BTs.
6. Tests validate the candidate outputs before promotion.

## Safety Boundary

LLMs do not get direct motion authority. Codex/OpenEvolve may generate:

- refined prompts,
- markdown plans,
- behavior-tree JSON,
- patch proposals,
- debug plans.

Deterministic code must still validate schemas, route through Redis contracts,
honor leases, and obey ROS/controller safety limits.
