# Learning Harness Documentation

This directory documents the current contract for
`/home/jetson1/.learning-harness`.

The harness is the orchestration, testing, logging, behavior-tree, and
OpenEvolve layer around the robot. It does not own the robot OS checkout.
The robot brain checkout is referenced directly through environment
variables:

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

Do not recreate `/home/jetson1/.learning-harness/innate-os`. The harness
should talk to `/home/jetson1/innate-os` directly.

## What Lives Here

| Path | Purpose |
| --- | --- |
| `bin/harness` | Main CLI dispatcher |
| `cmd/` | Shell subcommands for stack, BT, OE, refs, HF, and runtime actions |
| `contracts/` | JSON/YAML schemas for BTs, events, routes, channels, and plans |
| `learning-harness/` | Behavior-tree JSON assets and proposed tree outputs |
| `oe-skills/` | OpenEvolve projects for plan refinement and debug planning |
| `pylib/harness/` | Small Python helpers used by skills, agents, tests, and CLIs |
| `runs/` | Runtime output: trials, logs, OE runs, generated artifacts |
| `state/` | Pids, stack state, mounted refs config, message logs, secrets |
| `tests/` | Local unit/regression tests for the harness itself |

Skills and agents live outside this repository:

```text
/home/jetson1/skills
/home/jetson1/agents
```

## Reading Order

1. [getting-started.md](getting-started.md): commands for setup, status,
   tests, stack bringup, and safe operation.
2. [architecture.md](architecture.md): process model, safety boundaries, and
   how Codex, Redis, BTs, ROS, and the robot brain relate.
3. [bt-authoring.md](bt-authoring.md): JSON behavior-tree schema, authoring
   rules, and patch/refine workflow.
4. [data-pipeline.md](data-pipeline.md): trial directories, sidecars,
   `episode.h5`, HF upload, and pruning.
5. [troubleshooting.md](troubleshooting.md): common runtime failures and
   recovery commands.
6. [info/INTERFACING.md](info/INTERFACING.md): direct interface contracts
   between the harness, Redis, ROS, skills, agents, and `innate-os`.
7. [info/LOOP.md](info/LOOP.md): trial, postmortem, OE, and BT refinement loop.
8. [info/RECOMMENDATIONS.md](info/RECOMMENDATIONS.md): current cleanup and
   integration priorities.

## Current Model Contract

The active reasoning provider path is model-agnostic through `llm-shim`:

- `harness llm-shim up` starts an OpenAI/Anthropic-compatible HTTP shim on
  `http://127.0.0.1:11435`.
- `harness codex-shim ...` remains a compatibility alias, but new docs and
  scripts should use `harness llm-shim`.
- OpenEvolve projects use `${HARNESS_OE_MODEL}` and
  `${HARNESS_OE_API_BASE}`. `harness oe` also passes those values as CLI
  overrides unless the caller supplies `--primary-model` or `--api-base`.
- No Anthropic API key is required for the default path.

The docs and prompts should say “LLM shim” unless they are describing a
specific provider or legacy compatibility.

## Safety Rules

1. A plain `harness up` starts listen/log services only. Use
   `harness up --with-motion` for motion-capable continuous services.
2. No arm or base motion should occur without a current task/lease and a
   named skill or BT source.
3. LLM output can propose text, plans, BTs, or patches. Deterministic
   services and validators own execution, leases, muxing, and safety limits.
4. The harness writes to `runs/` and `state/`; it should not mutate
   `/home/jetson1/innate-os` as part of normal operation.
5. Test locally before promoting generated BT or skill changes.
