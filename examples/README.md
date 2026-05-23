# examples/

Per-pattern reference workflows. Each example is a self-contained
`workflow.yml` + minimal Python that the docs link to.

| Example | Pattern shown |
|---------|---------------|
| `two_thread_demo/`        | live_replanner + experiment_rewriter on a toy bus |
| `live_replanner/`         | Minimal `ctl.plan.amend` workflow |
| `experiment_rewriter/`    | Trigger -> window -> OE -> eval -> registry |
| `minimal_trial/`          | `harness up` + one trial loop with no LLM |

Phase 3 fills these in. The skeletons exist so the layout is real
and links from docs do not 404.
