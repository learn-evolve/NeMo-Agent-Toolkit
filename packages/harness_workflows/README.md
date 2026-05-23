# harness_workflows

NAT workflows the bridge dispatches to. Each subpackage is one
workflow with a uniform shape:

```
<workflow>/
  __init__.py            # docstring + eager-register entry
  register.py            # @register_function + FunctionBaseConfig stubs
  configs/
    config.yml           # NAT YAML wiring up control_flow primitives
```

| Workflow | Pattern | Triggered by |
|----------|---------|--------------|
| `planner` | **Mixture-of-Agents** — `sequential[parallel[codex_vlm_proposer, nano_llm_proposer, reasoning_llm_proposer], plan_aggregator]` | `ctl.task.set` |
| `postmortem` | `sequential[parallel[trajectory_analyzer, failure_classifier, skill_proposer, narrator_recap], postmortem_aggregator]` | `ctl.trial.stop` |
| `experiment_rewriter` | `router_agent` over `{tree_rewriter, skill_rewriter, prompt_rewriter}` | streak / `ctl.trial.stop` / voice |
| `live_replanner` | latency-budgeted replanner leaf, ready for `reasoning_agent` | per-BT-tick |
| `corrector` | subagent of `experiment_rewriter` | dispatched by rewriter |
| `skill_author` | `sequential_executor` of `[diff_draft, syntax_check, write_to_proposed]` | rewriter promotion path |
| `skill_tester` | `sequential_executor` of `[load_proposed, run_trials, score]` | after `skill_author` |
| `narrator` | own pubsub on `ctl.skill.narrator.*`, emits to `/brain/tts` | always |

## Codex as VLM

The planner's first proposer (`codex_vlm_proposer`) shells out to
`codex --yolo` with the prompt prefix:

> You are the J-3SO robot's vision. Describe the scene in 3 sentences
> and propose a skill chain to satisfy this goal. Goal: \<input\>

It captures stdout and emits it as a JSON block under the proposer
name. `parallel_executor` concatenates it with the LLM proposers'
blocks; `plan_aggregator` then fuses everything into a single
`PlanResponse`.

Leaf bodies are deterministic by default so the workflows load and
exercise end-to-end without Codex or the LLM shims being up. The real
adapters plug in at the function boundary, not by changing the workflow
shape.

## Shared config

Every workflow inherits `shared/configs/base.yml` for telemetry and uses
`shared/prompts/*.txt` for agent prompts. The role map is
`shared/configs/agent_roles.yml`.

## Register everything via one entry-point

`pyproject.toml` declares:

```toml
[project.entry-points."nat.components"]
harness_workflows = "harness_workflows"
```

Importing `harness_workflows` triggers `_eager_register()` which walks
every subpackage and imports its `register.py`. Each
`@register_function` populates NAT's `GlobalTypeRegistry`, after which
the workflow YAMLs are loadable by `nat run`, `nat serve`, or the
bridge.
