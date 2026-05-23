# Getting Started

## Environment

Source the harness environment in any shell that will run harness commands:

```sh
source /home/jetson1/.learning-harness/env.sh
```

The `.env` file currently pins the external roots:

```sh
INNATE_OS_ROOT=/home/jetson1/innate-os
INNATE_OS_DIR=/home/jetson1/innate-os
HARNESS_SKILLS_ROOT=/home/jetson1/skills
HARNESS_AGENTS_ROOT=/home/jetson1/agents
LLM_SHIM_BACKEND=codex
LLM_SHIM_MODEL=gpt-5.4-mini
HARNESS_REASONING_BASE_URL=http://127.0.0.1:11435
HARNESS_REASONING_API_BASE=http://127.0.0.1:11435/v1
```

There should be no `/home/jetson1/.learning-harness/innate-os` directory or
symlink. Use `/home/jetson1/innate-os` directly.

## Run Tests

The local harness unit/regression suite is:

```sh
cd /home/jetson1/.learning-harness
uv run pytest
```

`harness test-cycle` is a broader smoke test over external skills and agents.
It can fail for missing runtime services or dependencies that are outside the
harness repository, so use `uv run pytest` as the fast harness-only signal.

## Bring Up Safe Services

```sh
harness up
harness status
```

A plain `harness up` starts safe listen/log services and supporting tools. It
does not start motion-capable continuous services by default.

To include the motion/task stack:

```sh
harness up --with-motion
```

Use the motion form only when the robot is physically ready and you intend to
run tasks.

## Reasoning Shim

OpenEvolve and compatible agents use:

```sh
harness llm-shim up
harness llm-shim status
harness llm-shim ping
```

The old provider-specific alias still works, but new scripts should avoid it:

```sh
harness llm-shim up
```

That command is an alias to the same model-agnostic shim.

Change backend/model globally by editing `.env`:

```sh
LLM_SHIM_BACKEND=codex
LLM_SHIM_MODEL=<model-id>
```

OpenEvolve can be overridden per invocation:

```sh
harness oe run task_prompt_refine --primary-model <model-id>
```

## Behavior Trees

Validate the main BT assets:

```sh
harness bt validate /home/jetson1/.learning-harness/learning-harness/root.json
harness bt validate /home/jetson1/.learning-harness/learning-harness/smoke-root.json
```

Run a BT manually:

```sh
harness bt run /home/jetson1/.learning-harness/learning-harness/smoke-root.json --trace
```

The `harness start` shortcut runs the configured root tree through the
`bt-runner` skill.

## OpenEvolve

List projects:

```sh
harness oe list
```

Run a short project:

```sh
harness oe run task_prompt_refine --iterations 2
```

Gather failure context and evolve a debug plan:

```sh
harness oe stuck --cycles 10 --note "describe the repeated failure"
```

Outputs land under:

```text
/home/jetson1/.learning-harness/runs/oe/<project>/<timestamp>/
```

## Observe the Robot Bus

```sh
harness observe
redis-cli psubscribe '*'
```

`harness observe` is a bounded snapshot. `redis-cli psubscribe '*'` is the
raw live bus.

## Foxglove

Foxglove is managed by:

```sh
harness foxglove up
harness foxglove url
```

The default URL is:

```text
ws://<robot-ip>:8765
```

Useful topics depend on the current ROS bringup, but usually include cameras,
depth, `/joint_states`, `/odom`, `/cmd_vel`, `/brain/chat_in`,
`/brain/chat_out`, `/brain/tts`, and `/harness/*` text streams.

## Stop Services

```sh
harness down
```

Stop a single component:

```sh
harness down llm-shim
harness down continuous
harness down foxglove
```
