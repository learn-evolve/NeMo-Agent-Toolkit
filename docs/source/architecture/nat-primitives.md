# NAT primitives we use directly

This is the map of every NeMo Agent Toolkit (NAT) module we adopt
wholesale, the rough surface area, and *where in this repo* we wire it
in. Read this before writing anything that "looks like an orchestration
helper" — odds are NAT already ships it. If it doesn't, prefer a thin
wrapper over a from-scratch implementation.

All NAT paths below are relative to the upstream checkout at
`/tmp/nemo-agent-toolkit/`. NAT installs into our `dev` extra as
`nvidia-nat[langchain,profiler,phoenix,eval,atif]` plus the
`nvidia-nat-mcp`, `nvidia-nat-a2a`, and `nvidia-nat-opentelemetry`
sibling packages. **LangGraph 1.0.5+ is pulled transitively via
`nvidia-nat-langchain`** — every agent under
`packages/nvidia_nat_langchain/src/nat/plugins/langchain/agent/` is a
compiled `langgraph.StateGraph` under the hood, and our `planner` /
`postmortem` / `experiment_rewriter` workflows reuse those agents
verbatim instead of building bespoke state machines.

## 0. Mixture-of-Agents with Codex as the VLM

The **planner workflow** is shaped like NAT's classical
Mixture-of-Agents but corrected for vision: the first proposer is
**Codex acting as the VLM**, the second is a fast nano LLM, the third
is a slower reasoning LLM. They all run concurrently under
`parallel_executor`; a `chat_completion`-style aggregator fuses the
three blocks into a single `PlanResponse`. See
[`packages/harness_workflows/planner/configs/config.yml`](../../../packages/harness_workflows/planner/configs/config.yml)
and `planner/register.py` for the wiring. The Codex proposer shells
out to `codex --yolo -p "...goal..."` and treats stdout as the scene
description + skill chain proposal.

## 1. Function registration + workflow assembly

| NAT surface | Our usage |
|-------------|-----------|
| `@register_function(config_type=...)` + `FunctionBaseConfig(name="...")` (`packages/nvidia_nat_core/src/nat/cli/register_workflow.py`) | Every harness workflow leaf — `harness_workflows/<name>/register.py`. |
| `FunctionGroup`, `@register_function_group`, `@register_per_user_function_group` (`packages/nvidia_nat_core/src/nat/builder/function.py`) | `harness_oe.OEProjectGroup` exposes one function per OE project. |
| `WorkflowBuilder.from_config(config)` (`packages/nvidia_nat_core/src/nat/builder/workflow_builder.py`) | `harness_core.bridge` builds the workflow once per process. |
| `Workflow.run(message)` + `Runner.result()` (`packages/nvidia_nat_core/src/nat/builder/workflow.py`) | The bridge invokes the per-`ctl.agent.*.invoke` workflow this way. |
| `nat.runtime.loader.load_workflow(config_file)` | One-shot YAML -> live workflow for `nat start` and `harness up`. |

**Rule.** Do not write a "registry of functions". Use the global type
registry that `@register_function` already populates and load it via
`load_config` -> `WorkflowBuilder`.

## 2. Control-flow primitives (handoffs)

All in `packages/nvidia_nat_langchain/src/nat/plugins/langchain/control_flow/`,
exposed as `FunctionBaseConfig` subclasses you reference by `_type` in
the workflow YAML.

| NAT primitive | Use this for |
|---------------|--------------|
| `sequential_executor` | The planner chain: refine prompt -> synth plan -> emit BT diff. Tool outputs feed straight into the next tool input. |
| `parallel_executor` | The **postmortem** workflow — fan out per-leaf analyzers, gather results. |
| `router_agent` | The **experiment-rewriter** trigger router — pick which OE project to run given the trigger payload (`evt.attempt.failure` vs `evt.skill.gap` vs operator interrupt). |
| `reasoning_agent` | The **live_replanner** decision step — small reasoning LLM proposes an in-flight `ctl.plan.amend` patch. |

### Mixture-of-Agents shape (planner workflow)

```yaml
functions:
  codex_vlm_proposer:     { _type: codex_vlm_proposer }     # codex --yolo subprocess
  nano_llm_proposer:      { _type: nano_llm_proposer }      # via LOW shim
  reasoning_llm_proposer: { _type: reasoning_llm_proposer } # via HIGH shim
  plan_aggregator:        { _type: plan_aggregator }
  planner_parallel:
    _type: parallel_executor
    tool_list: [codex_vlm_proposer, nano_llm_proposer, reasoning_llm_proposer]
    return_error_on_exception: true
workflow:
  _type: sequential_executor
  tool_list: [planner_parallel, plan_aggregator]
```

This is the canonical pattern for "consult N reasoners with different
strengths and have one of them write the final answer". Reuse it
verbatim for any future workflow that needs heterogeneous proposers.

### LangGraph state graphs we expose

For workflows that need a state graph the control_flow primitives
can't express (loops with shared state, branching on a Pydantic
state field, etc.), build the graph in
`packages/harness_workflows/<name>/state_graph.py` with
`langgraph.StateGraph` and wrap it as a NAT function via
`langgraph_wrapper`:

```yaml
workflow:
  _type: langgraph_wrapper
  dependencies: [packages/harness_workflows/<name>]
  graph: packages/harness_workflows/<name>/state_graph.py:graph
```

NAT's LangChain callback bridge auto-mirrors every LLM and tool call
inside the graph onto `IntermediateStepManager` so our profiler and
the bridge's `evt.llm.span.*` mirror keep working. Node entry/exit is
not tracked automatically; if you need that, decorate the node
callables with `@track_function()` from
`nat.profiler.decorators.function_tracking`.

**Rule.** Compose workflows from these executors in YAML. Do not write
a custom state machine in Python unless one of the four genuinely
cannot model your handoff.

## 3. Observability: IntermediateStep + Subject + Context

| NAT surface | Our usage |
|-------------|-----------|
| `Context.get()` (`packages/nvidia_nat_core/src/nat/builder/context.py`) | Every workflow inherits a Context. The bridge attaches the Redis publisher as a `Subject` subscriber so each in-process step also fans out as `evt.llm.step` on Redis. |
| `IntermediateStepManager.push_intermediate_step(payload)` (`packages/nvidia_nat_core/src/nat/builder/intermediate_step_manager.py`) | Custom telemetry points inside `harness_workflows/*` emit through this. |
| `Subject` (`packages/nvidia_nat_core/src/nat/utils/reactive/subject.py`) | Used as the in-process bus when two workflows on the same process talk; only crosses to Redis at the bridge boundary. |
| `Context.push_active_function(name, input_data)` | Manual span open/close in custom code paths. |

**Rule.** Inside a workflow we never `print()` or `log.info()` for
telemetry. We push an IntermediateStep. The bridge subscribes once
and republishes to Redis so external observers (dashboards, `harness_eval`)
keep working.

## 4. Middleware (retries, cache, timeout, dynamic wrap-all)

| NAT surface | Our usage |
|-------------|-----------|
| `RetryMixin` + `patch_with_retry` (`packages/nvidia_nat_core/src/nat/data_models/retry_mixin.py`, `nat/utils/exception_handlers/automatic_retries.py`) | Every LLM config in `harness_workflows/*` mixes in `RetryMixin`. The shim layer (`llm-shim`) keeps doing its own retries; this is *additional*. |
| `cache_middleware` (`packages/nvidia_nat_core/src/nat/middleware/cache/`) | Wrap `prompt_refine` and `narrator` calls — same scene -> same narration. |
| `timeout_middleware` | Hard-cap the `live_replanner` workflow at 500 ms; failure to budget is the *correct* signal that we should fall back to whatever the BT was going to do. |
| `dynamic_function_middleware` | Project-wide telemetry attach (every workflow fn gets profiler attached). |

**Rule.** Retries on LLM clients live in `RetryMixin` (config-level).
Per-function policy (timeout, cache, dedupe) lives in middleware
configured via the workflow YAML. Do not write `try/except + sleep`.

## 5. Telemetry export

| NAT surface | Our usage |
|-------------|-----------|
| `nvidia-nat-opentelemetry` (`packages/nvidia_nat_opentelemetry/`) | OTel exporter sidecar in Phase 4; reads the IntermediateStep stream. |
| `nvidia-nat-phoenix` (`packages/nvidia_nat_phoenix/`) | Phoenix UI export for browsing rewrite proposals. |
| `nvidia-nat-profiler` `@track_function` (`packages/nvidia_nat_profiler/.../function_tracking.py`) | Attach to every workflow leaf for token/latency capture. |

## 6. Trajectories + eval

| NAT surface | Our usage |
|-------------|-----------|
| `nvidia-nat-atif` `ATIFTrajectory`, `ATIFStep`, `ATIFToolCall` (`packages/nvidia_nat_atif/src/nat/atif/`) | `harness_eval.trial_to_atif` converts a finished trial directory into an ATIFTrajectory. |
| `nvidia-nat-eval` `EvaluationHarness`, `EvalAtifAdapter` (`packages/nvidia_nat_eval/src/nat/plugins/eval/runtime/`) | `harness eval run` wraps `nat eval` against `contracts/eval-scenarios/`. |
| `IntermediateStepToATIFConverter` (`packages/nvidia_nat_core/src/nat/utils/atif_converter.py`) | One-shot conversion from a workflow's step stream to ATIF; the bridge accumulates these per `ctl.trial.*`. |

## 7. External protocols (A2A, MCP)

| NAT surface | Our usage |
|-------------|-----------|
| `nvidia-nat-a2a` server (`packages/nvidia_nat_a2a/.../server/`) | Phase 4: expose `live_replanner` and `experiment_rewriter` as A2A agents so a remote orchestrator can call them. |
| `nvidia-nat-a2a` client (`packages/nvidia_nat_a2a/.../client/client_impl.py`) | Phase 4: register remote operator agents (Codex, Claude) as `FunctionGroup`s. |
| `nvidia-nat-mcp` server (`packages/nvidia_nat_mcp/.../server/`) | Phase 4: expose `harness_registry` queries as MCP tools to whichever IDE/agent is consuming. |
| `nvidia-nat-mcp` client | Pull in third-party MCP tools without writing wrappers. |

## 8. Plugin discovery (entry-points)

NAT uses pyproject `[project.entry-points]` groups for discovery:

- `nat.components` — tools, LLMs, middleware, embedders, function groups.
- `nat.front_ends` — `nat start <name>` plugins.
- `nat.cli` — top-level `nat <subcommand>` plugins.
- `nat.evaluators` — eval plugins.
- `pytest11` — pytest fixtures.

Every harness package registers under the right group. `harness_cli`
registers `nat.cli` subcommands (`up`, `down`, `ingest`, `learn`,
`oe`, `skill-eval`) and re-exports them as the `harness` console-script.

## 9. CLI

The upstream `nat` Click group (entrypoint `nat.cli.main:run_cli`,
defined in `packages/nvidia_nat_core/src/nat/cli/`) is our base CLI. We
ship `harness` as a thin alias that pre-loads our default config
search path. The same subcommands appear under both `nat <verb>` and
`harness <verb>`.

## 10. Tests

`nvidia-nat-test` (`packages/nvidia_nat_test/`) registers as a pytest11
plugin and exports:

- `MockLLMConfig(name="nat_test_llm")` — cycles canned responses.
- Echo / streaming reference function configs.
- `simple_config_file`, `echo_config_file` fixtures pointing at example
  YAMLs (we add `harness_simple_config_file` in `harness_test/` for our
  own workflow YAMLs).

**Rule.** Use the upstream pytest plugin. `harness_test/` adds robot-
specific fixtures (fake Redis, fake ROS publisher) but never
re-implements an LLM mock.

---

## What we still own (NAT has no equivalent)

1. **Redis pub/sub bridge.** `harness_core.bus` + `harness_core.bridge`.
   The bridge subscribes the channels in `contracts/routes.yaml`, builds a
   NAT workflow per `target`, and on each Redis message calls
   `Workflow.run(message)`. It also subscribes to the workflow's
   IntermediateStep stream and mirrors selected events back to Redis.
2. **Behavior tree integration.** `harness_core.bt_observer` reads
   `evt.attempt.*` and emits the synthetic `evt.bt.tick` stream Phase 3
   workflows consume. The BT runner skill itself is external and unchanged.
3. **Two-thread scheduling.** `live_replanner` and `experiment_rewriter`
   are both NAT workflows, but the trigger logic + window capture +
   debounce live in `harness_workflows/_shared/`.
4. **Rewrite registry.** `harness_registry` is a SQLite catalog of
   rewrite proposals + promotion gate. NAT has no equivalent.
5. **OpenEvolve integration.** `harness_oe` keeps the existing OE
   projects under `harness_oe/projects/` and exposes them as a NAT
   `FunctionGroup`.
