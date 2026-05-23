# Improve workflows

Phase 4 lands per-LLM-call profiler + Phoenix exporter + budgets.

Planned content:

- How to read `evt.llm.span.<agent>` traces.
- How to set per-agent `max_tokens`/`max_latency_s` in
  `contracts/llm_budgets.yaml`.
- How `evt.llm.budget_exceeded` flows back into the rewriter as a
  signal that an agent should be re-authored.
