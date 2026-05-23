# Interface Contracts

This file documents how `/home/jetson1/.learning-harness` interfaces with the
external robot and learning components.

## Direct Paths

The harness should use explicit paths from `.env`:

```sh
INNATE_OS_ROOT=/home/jetson1/innate-os
INNATE_OS_DIR=/home/jetson1/innate-os
HARNESS_SKILLS_ROOT=/home/jetson1/skills
HARNESS_AGENTS_ROOT=/home/jetson1/agents
```

There is intentionally no harness-local `innate-os` checkout or symlink.

| Path | Owner | Harness role |
| --- | --- | --- |
| `/home/jetson1/.learning-harness` | Harness | CLI, contracts, BT assets, OE projects, tests, runtime state |
| `/home/jetson1/innate-os` | Robot brain | ROS graph, drivers, brain primitives, cloud nodes |
| `/home/jetson1/skills` | Skills repo | Executable skills and continuous services |
| `/home/jetson1/agents` | Agents repo | Mid/high reasoning agents |

## CLI Interfaces

`bin/harness` dispatches to shell scripts under `cmd/`.

Important command groups:

| Group | Backing script | Role |
| --- | --- | --- |
| `harness up/down/status` | `cmd/stack/up.sh` | Process supervision |
| `harness redis` | `cmd/stack/redis.sh` | Redis lifecycle |
| `harness llm-shim` | `cmd/stack/llm_shim.sh` | OpenAI/Anthropic-compatible local LLM endpoint |
| `harness bt` | `cmd/learn/bt.sh` | Dispatch to `/home/jetson1/skills/bt-runner/skill.py` |
| `harness oe` | `cmd/learn/oe.sh` | Run OpenEvolve projects |
| `harness observe` | `cmd/learn/observe.sh` | Snapshot Redis/robot observations |
| `harness hf` | `cmd/learn/hf.sh` | HF upload wrappers |

## Redis Bus

Redis is the primary runtime interface between harness skills, agents, BTs,
and robot bridges.

Core channel families:

| Family | Purpose |
| --- | --- |
| `ctl.trial.*` | Trial lifecycle |
| `ctl.task.*` | Task commands and completion |
| `ctl.voice.*` | Voice-derived tasks, commands, feedback |
| `ctl.agent.*` | Agent invocation requests |
| `ctl.plan.*` | Plan amend/apply/reject/current |
| `evt.log` | Canonical structured log event |
| `evt.annotate` | Annotations |
| `evt.attempt.*` | Attempt failures/results |
| `obs.*` | Proprioception, images, robot observations |
| `act.*` | Action commands/records |
| `swarm.narration.*` | Narration text and numeric metrics |

BTs should prefer `bus_emit` and `bus_wait` over direct controller calls.

## ROS Surface

The harness depends on `innate-os` for ROS. Common topics/services consumed or
observed by harness tools include:

| ROS name | Harness use |
| --- | --- |
| `/joint_states` | Proprioception into `obs.proprio` |
| `/odom` | Base pose/twist into `obs.proprio` |
| `/mars/main_camera/left/image_raw` | Head camera image |
| `/mars/main_camera/right/image_raw` | Stereo/right camera image |
| `/mars/main_camera/depth/image_rect_raw` | Depth |
| `/mars/arm/image_raw` | Wrist camera |
| `/mars/arm/state` | Arm telemetry |
| `/cmd_vel` | Base command stream |
| `/brain/chat_in` | Speech text input |
| `/brain/chat_out` | Brain text output |
| `/brain/tts` | TTS |
| `/harness/*` | Text/log/narration playback streams when bridged |

Exact availability depends on the current `maurice_bringup` launch args and
whether ROS has been sourced.

## `obs_bridge`

`obs_bridge` is the ROS/Redis bridge under `innate-os`. It is now normally
managed by `maurice_bringup`; `harness up obs_bridge` remains available for
standalone use.

Check it with:

```sh
harness status
ps -ef | grep obs_bridge_node
harness observe
```

## Reasoning Endpoint

The compatible endpoint is:

```text
http://127.0.0.1:11435/v1
```

`bin/llm-shim` implements the server. It:

- accepts OpenAI Chat Completions requests,
- accepts Anthropic Messages requests,
- maps legacy remote model names to the configured local model,
- routes requests through the selected backend,
- uses local `codex exec` only when `LLM_SHIM_BACKEND=codex`,
- supports data-image blocks for OpenAI-shaped requests,
- does not require an Anthropic API key.

Tool-use in Anthropic-shaped requests is translated into a JSON envelope for
Codex to emit. This is compatibility glue, not a real Anthropic Code session.

## OpenEvolve Interface

`harness oe run <project>` expects:

```text
oe-skills/<project>/initial_program.*
oe-skills/<project>/evaluator.py
oe-skills/<project>/config.yaml
```

It then runs:

```text
vendor/openevolve/openevolve-run.py <initial> <evaluator> --config <config> --output runs/oe/<project>/<timestamp>
```

Unless `--no-shim` is passed, it starts `llm-shim` first.

`harness oe` injects model/API overrides from environment:

```sh
HARNESS_OE_MODEL=${HARNESS_REASONING_MODEL}
HARNESS_OE_API_BASE=${HARNESS_REASONING_API_BASE}
```

Caller-provided `--primary-model`, `--secondary-model`, or `--api-base`
arguments take precedence.

## Context Gathering

`harness oe stuck` runs `cmd/learn/oe_gather_context.py`, which scans
`runs/` and writes:

```text
oe-skills/stuck/context/manifest.json
oe-skills/stuck/context/recent_failures.md
oe-skills/stuck/context/already_tried.md
oe-skills/stuck/context/narration_tail.txt
oe-skills/stuck/context/trials/<id>/...
```

The evolved program is scored by `oe-skills/stuck/evaluator.py`.

## Local Python Helpers

`pylib/harness/` is exposed through `PYTHONPATH` by `env.sh`; it is not an
installed package. Important helpers:

| Module | Role |
| --- | --- |
| `bt_compile.py` | Compile/validate BT JSON and implement pure Python leaves |
| `bus_log.py` | JSON stdout logger and best-effort `evt.log` publisher |
| `inventory.py` | Build capability/context inventories from skills, agents, brain, and harness |
| `narration.py` | Structured narration and metric publisher |
| `trial_index.py` | Write LLM-readable `index.json` for trials |
| `validators.py` | Pure `(ok, reason)` validators |
| `verify.py` | Best-effort inspect-scene verification helper |
