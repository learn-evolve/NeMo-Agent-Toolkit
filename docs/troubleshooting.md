# Troubleshooting

## Fast Health Checks

```sh
source /home/jetson1/.learning-harness/env.sh
harness status
redis-cli ping
harness llm-shim status
harness observe
uv run pytest
```

If `harness observe` returns proprio or image data, Redis and at least part of
the robot observation bridge are working.

## Missing Brain Path

The harness should use:

```sh
INNATE_OS_ROOT=/home/jetson1/innate-os
INNATE_OS_DIR=/home/jetson1/innate-os
```

Check:

```sh
grep -E '^(INNATE_OS_ROOT|INNATE_OS_DIR)=' /home/jetson1/.learning-harness/.env
test ! -e /home/jetson1/.learning-harness/innate-os
test -d /home/jetson1/innate-os
```

If `/home/jetson1/.learning-harness/innate-os` exists, remove it only after
confirming it is not the real checkout:

```sh
stat /home/jetson1/.learning-harness/innate-os
stat /home/jetson1/innate-os
```

## Redis Down

```sh
harness redis status
harness redis up
redis-cli ping
```

If continuous services died during Redis startup, rerun:

```sh
harness up
```

or restart the affected service:

```sh
harness restart low-ingest
```

## LLM Shim Down

OpenEvolve and many model-backed services need the local compatible endpoint:

```sh
harness llm-shim up
harness llm-shim ping
harness llm-shim logs 100
```

Compatibility alias:

```sh
harness llm-shim status
```

If `llm-shim` cannot start, confirm the Codex CLI is installed and logged in:

```sh
command -v codex
codex --help
```

## OpenEvolve Fails

Start with:

```sh
harness oe list
harness llm-shim ping
harness oe run task_prompt_refine --iterations 1
```

Then inspect:

```sh
ls -td /home/jetson1/.learning-harness/runs/oe/*/* | head
harness llm-shim logs 200
```

OpenEvolve model selection comes from `HARNESS_OE_MODEL`, falling back to
`HARNESS_REASONING_MODEL`. Override per run with `--primary-model`.

## Behavior Tree Validation Fails

```sh
harness bt validate /home/jetson1/.learning-harness/learning-harness/root.json
uv run pytest tests/test_bt_assets.py
```

Common causes:

- subtree path typo,
- schema field typo,
- missing finite timeout,
- generated proposal placed directly into `subtrees/` without review,
- stale schema cache in a long-running process.

## Robot Moves Without a Task

Stop leased search/explore channels first:

```sh
redis-cli publish ctl.base_explore.set '{"mode":"off","source":"operator"}'
redis-cli publish ctl.arm_explore.set '{"mode":"off","source":"operator"}'
redis-cli publish ctl.arm.focus_preset '{"preset":"","source":"operator"}'
```

Then inspect command streams:

```sh
ros2 topic echo /cmd_vel --once
ros2 topic echo /mars/arm/commands --once
ros2 topic echo /joint_states --once
```

Use `harness down continuous` if the source is unclear.

## Voice Not Routed

```sh
ros2 topic echo /brain/chat_in --once
redis-cli psubscribe 'ctl.voice.*' 'evt.voice.*'
harness logs voice_router 100
```

The usual pattern is:

```text
/brain/chat_in -> voice_router -> ctl.voice.task or ctl.voice.command
```

## Stuck on a Repeated Failure

Bundle the latest failure context and evolve a debug plan:

```sh
harness oe stuck --cycles 10 --note "what you see failing"
```

Read:

```sh
latest=$(ls -td /home/jetson1/.learning-harness/runs/oe/stuck/* | head -1)
find "$latest" -maxdepth 3 -type f | sort
```

The context gatherer copies recent failing trial metadata, log tails,
narration tails, and postmortem proposals into
`oe-skills/stuck/context/` before the OE run.
