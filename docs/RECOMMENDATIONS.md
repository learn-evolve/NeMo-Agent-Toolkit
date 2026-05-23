# Recommendations

## Keep the Path Boundary Simple

Do not mount, clone, or symlink `innate-os` inside `.learning-harness`.
Reference the real checkout directly:

```sh
INNATE_OS_ROOT=/home/jetson1/innate-os
INNATE_OS_DIR=/home/jetson1/innate-os
```

This avoids accidental edits to a duplicate tree and makes process listings,
logs, and stack scripts easier to reason about.

## Keep Provider Names Behind the Shim

The runtime uses a model-agnostic LLM shim:

- `bin/llm-shim` contains the actual LLM-compatible server.
- `harness llm-shim` is the primary command.
- Provider-specific names are compatibility wrappers only.

Prefer `LLM_SHIM_*` env vars. Use provider names only as backend values,
model IDs, or compatibility aliases.

## Make OE Context Explicit

`harness oe stuck` gathers good failure context. The prompt-refine and
plan-synth projects should use the same explicit context discipline:

- write invocation-specific context files,
- include a manifest,
- score whether generated output cites real files/channels/tools,
- avoid relying on a model to discover all context from the filesystem.

Use `harness.inventory.write_full_oe_context()` for broad context bundles.

## Keep Plain `harness up` Safe

Do not add motion-capable services to the default safe start set. New services
that can move base or arm should be added to `MOTION_CONTINUOUS_SERVICES` in
`cmd/stack/up.sh` so they require:

```sh
harness up --with-motion
```

## Broaden Tests Carefully

The current local test suite is pure and safe. Add more tests in this order:

1. More schema/asset tests for BTs and contracts.
2. Pure unit tests for shell-generated files and Python helpers.
3. Dry-run tests for OE context gathering.
4. Integration tests behind explicit opt-in env vars for Redis, ROS, and robot
   motion.

Do not make `uv run pytest` depend on a live robot.

## Per-Skill `eval.py` vs. Base Evaluator

`~/skills/_skill_eval` is the canonical evaluator. Most skills should only
ship `eval/scenarios.yaml` + `eval/expected.yaml` and rely on it. Write a
per-skill `eval.py` override only when:

- the scenario needs **hardware-conditional branching** (skip frames when no
  camera, retry-with-different-params loops),
- the verdict requires **custom frame scoring** beyond bus-trace diff (e.g.
  pixel-space pose check, depth-image sanity),
- the skill drives a **non-bus side-effect** that has to be inspected
  directly (filesystem, external API).

If the scenario can be described as "send these bus messages, expect this
trace, optionally these frames" — keep it in YAML. Overrides are a
maintenance cost: they bypass the shared report formatter and skip future
`_skill_eval` upgrades automatically.

## Generated Output Policy

Generated plans and BTs should land in proposed/output directories first:

```text
trees/proposed/
runs/oe/<project>/<timestamp>/
```

Promotion should require validation and review. This keeps Codex/OE useful for
iteration without handing it unbounded runtime authority.
