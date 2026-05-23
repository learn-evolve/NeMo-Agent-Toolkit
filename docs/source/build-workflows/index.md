# Build workflows

How to author a NAT workflow inside `packages/harness_workflows/`.

Phase 2 populates this section with:

- Workflow YAML layout (multi-LLM `llms:` block, `functions:`,
  `workflow:` root, control_flow primitives).
- How to wire a workflow into the bridge so it gets invoked from a
  Redis channel.
- Convention for output channels and trace_id propagation.
- Testing pattern using `harness_test.replay_trial`.

Until then, see the workflow YAML examples in
`/tmp/nemo-agent-toolkit/examples/control_flow/` upstream.
