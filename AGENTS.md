# AGENTS.md — coding-agent rules for `.learning-harness`

This repository is the **NVIDIA NeMo Agent Toolkit (NAT)** based
learning harness. Keep it small: contracts, workflow wrappers, health,
logging, eval/registry boundaries, and CLI glue.

If you are a coding agent reading this, internalize the four sections below
before touching code.

## 1. Scope boundary

This rewrite is `.learning-harness/` only. Do NOT modify:

- `/home/jetson1/skills/*` (43 runtime skills, owned externally)
- `/home/jetson1/agents/*` (6 process-supervised agents, owned externally)
- `/home/jetson1/innate-os/*` (the robot OS and ROS bridges)

The one allowed cross-boundary touch is adding `evt.bt.tick` /
`evt.bt.leaf.transition` emit calls inside
`/home/jetson1/skills/behavior-tree-runner/skill.py`, and only with
user confirmation. Until then, derive BT state from existing
`evt.attempt.*` events inside `harness_core.bt_observer`.

## 2. Use NAT directly — do not reinvent

`nvidia-nat[langchain,profiler,phoenix,eval,atif]` is installed through
the workspace `dev` extra. The vendor checkout is reference-only and must
not be used as a path dependency. Adopt NAT machinery directly. The map
of reusable primitives lives in
[docs/source/architecture/nat-primitives.md](docs/source/architecture/nat-primitives.md).
The hard rules:

| Concern                          | Use this from NAT                                                                       | Do NOT roll your own |
|----------------------------------|------------------------------------------------------------------------------------------|----------------------|
| Function registration            | `@register_function(config_type=...)` + `FunctionBaseConfig(name="...")`                | hand-written registries |
| Function groups                  | `FunctionGroup` (plus `@register_per_user_function_group` for stateful)                  | bag-of-modules |
| Workflow assembly                | `WorkflowBuilder.from_config(config)`, `Workflow.run(message)`, `Runner.result()`        | manual orchestration |
| YAML -> runtime                  | `nat.runtime.loader.load_workflow(config_file)`                                          | bespoke YAML loaders |
| Control flow (sequential/parallel/router/reasoning) | `nvidia-nat-langchain` `sequential_executor`, `parallel_executor`, `router_agent`, `reasoning_agent` | hand-rolled state machines |
| Per-call observability           | `Context.get().push_active_function(...)` / `IntermediateStepManager.push_intermediate_step` | print/log scattering |
| Reactive bus inside one process  | `nat.utils.reactive.Subject` -> `Context.subscribe(on_next=...)`                         | asyncio.Queue homebrew |
| Retries on LLM / HTTP clients    | `RetryMixin` + `patch_with_retry`                                                        | bespoke retry decorators |
| Function-level middleware        | `cache_middleware`, `timeout_middleware`, `dynamic_function_middleware`                  | hand-written wrappers |
| Telemetry export                 | `nvidia-nat-opentelemetry` + `nvidia-nat-phoenix`                                        | bespoke OTel glue |
| Profiling                        | `nvidia-nat-profiler` `@track_function`                                                  | hand-rolled timers |
| Eval                             | `nvidia-nat-eval` `EvaluationHarness`, `EvalAtifAdapter`                                 | bespoke eval runner |
| Trajectory format                | `nvidia-nat-atif` `ATIFTrajectory`, `ATIFStep`                                           | new format |
| External agent protocol          | `nvidia-nat-a2a` (server: expose workflow as A2A; client: register remote as `FunctionGroup`) | new wire |
| Tool protocol                    | `nvidia-nat-mcp` (server: expose workflow tools; client: register MCP server as group)   | new wire |
| Plugin discovery                 | pyproject `nat.components` / `nat.front_ends` / `nat.cli` entry-points                   | importlib magic |
| Test fixtures                    | `nvidia-nat-test` pytest plugin (`MockLLM`, `simple_config_file`, ...)                   | redefining fixtures |
| CLI                              | `nat start <front_end>`, plus our own `nat.cli` entry-points for harness verbs           | a parallel CLI binary |

What we **DO** still own — NAT has no equivalent:

- **Redis pub/sub bridge** — robot skills/agents/ROS already talk Redis.
  `harness_core.bus` keeps the cross-process boundary; in-process work uses
  NAT's `Context` / `Subject`. The bridge subscribes the relevant `ctl.*`
  channels and dispatches each to a NAT workflow via `WorkflowBuilder` +
  `Workflow.run()`.
- **Behavior trees** — `trees/*.json` runs in the external BT runner skill.
  Our role is to observe (`bt_observer`) and propose edits (`bt-author`).
- **Two-thread design** — `live_replanner` (NAT workflow, 500 ms budget,
  nano model, `ctl.plan.amend` output) vs `experiment_rewriter` (NAT
  workflow wrapping `harness_oe.runner` for whole-tree rewrites).
- **Rewrite registry** — `harness_registry` SQLite catalog of rewrite
  proposals, promotion gate emitting `evt.tree.promoted` /
  `evt.skill.promoted`.
- **OpenEvolve** — `harness_oe` keeps the existing OE projects under
  `packages/harness_oe/src/harness_oe/projects/`.

## 3. Wire contract preservation

These external interfaces are FROZEN. New code reads them; new code
does not invent new shapes for the same intent.

- **Redis channel names** (every `ctl.*`, `obs.*`, `evt.*`, `act.*`,
  `ctl.agent.<name>.invoke`/`.buffer`). Source of truth lives in
  [`contracts/channels.yaml`](../contracts/channels.yaml).
- **BT JSON tree format** (`contracts/bt.schema.json`). Trees under
  `trees/*.json` remain valid and unmodified.
- **`ctl.agent.<name>.invoke` envelope** `{channel, payload}` — external
  agents in `/home/jetson1/agents/*` still publish/subscribe these
  channels until traffic cuts over.
- **`runs/<exp>/<trial>/` layout** (episode.h5 + 8 JSONL sidecars).
- **OE project layouts** under
  `packages/harness_oe/src/harness_oe/projects/<project>/` (their internal
  shape is unchanged from the legacy `oe/<project>/`).
- **All env vars** previously set in `env.sh` (now collapsed into
  `scripts/env.sh`).
- **`harness` CLI verb surface** (`up`, `down`, `oe run`, `ingest`,
  `learn`, ...) — reimplemented as `nat.cli` entry-points in
  `packages/harness_cli/`, plus a thin `harness` console-script that
  forwards to `nat`.

## 4. Layout

```
.learning-harness/
  packages/             # NAT-style monorepo (7 packages)
    harness_core/       # bus + bridge + contracts + bt_observer + log-stream
    harness_workflows/  # NAT workflows (planner, postmortem, corrector,
                        # narrator, skill_author, skill_tester,
                        # live_replanner, experiment_rewriter)
    harness_registry/   # SQLite catalog of rewrite proposals + promotion
    harness_oe/         # OpenEvolve runner + projects/
    harness_eval/       # trial -> ATIF + `nat eval` wrapper
    harness_cli/        # `harness` verbs as NAT CLI entry-points
    harness_test/       # shared pytest fixtures, extends nvidia-nat-test
  examples/             # NAT-style per-pattern reference configs
  docs/source/          # Sphinx-style docs; architecture/ is the SSOT
  trees/                # BT JSON; proposed/ and promoted/ for rewriter
  scripts/              # bootstrap helpers + test.sh
  ci/                   # lint/test/format
  contracts/            # SINGLE SOURCE OF TRUTH for wire shapes
  conftest.py
  pyproject.toml        # workspace root (uv workspace)
  harness.code-workspace
```

## 5. Validation bar

Every purge or rewrite must keep this green:

```sh
./scripts/test.sh
```

At minimum, NAT config changes must be covered by
`packages/harness_workflows/tests/test_workflow_configs.py`, and contract
changes must round-trip against the legacy JSON/YAML files in
`packages/harness_core/tests/`.
