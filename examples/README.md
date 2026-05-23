# examples/

NAT-style per-pattern reference configs for the harness.

| Example | Status | What it shows |
|---------|--------|---------------|
| [`minimal_trial/`](minimal_trial/) | Phase 1b | One-leaf workflow that loads `harness_core.contracts.channels` and verifies every required Redis channel is declared. Used as the smoke test for `harness up` and CI. |

Future examples (added when the corresponding workflow lands):

| Example | Phase | Source workflow |
|---------|-------|-----------------|
| `two_thread_demo/` | 3 | Combination of `live_replanner` + `experiment_rewriter` against a fake bus. |
| `mixture_of_agents_planner/` | 2 | Codex-as-VLM + nano LLM + reasoning LLM proposers + aggregator (mirrors `packages/harness_workflows/planner/`). |
| `postmortem_parallel/` | 2 | `parallel_executor` over four analyzers + chat-completion aggregator. |
| `experiment_rewriter_router/` | 3 | `router_agent` over three rewriters. |

Run any example with:

```sh
nat run --config_file=examples/<name>/configs/config.yml --input "..."
```
