# harness-evolution

Slow-tier Claude agents: streaming planner and post-trial consolidator.

Implements §24.2 item #4 (Claude slow planner + consolidator) per
`~/.learning-harness/planning/`:

- `planner_claude.ClaudePlanner` — streams a 50-trial plan via the Anthropic
  SDK using `messages.stream()` with a `plan_emit_tool`; each emitted
  `TrialSpec` arrives as one `tool_use` block (§37.1, §37.5).
- `planner_stub.StubPlanner` — deterministic offline fallback for tests.
- `consolidate.Consolidator` — reads `runs/<exp_id>/trials/*` and streams
  `summary.md`, `proposal.md`, and `proposal.diff` from Claude (§37.6).
- `prompts/` — versioned system + user prompt strings.

All Anthropic calls are streaming, cancellable via `threading.Event`, and use
prompt caching on the system prefix.
