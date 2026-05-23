# Extend the harness

- **Add a new workflow:** create
  `packages/harness_workflows/src/harness_workflows/<name>/`,
  add a `workflow.yml` + `functions.py`, register it with the bridge
  in `packages/harness_core/.../bridge/registry.py` (Phase 1).
- **Add a new skill (external):** continue using the existing
  `/home/jetson1/skills/<name>/` layout. The harness does not own
  skill code; see [AGENTS.md](../../../AGENTS.md).
- **Add a new BT tree:** drop it under `trees/<name>.json` (root
  trees) or `trees/subtrees/<name>.json`. The behavior-tree-runner
  picks it up by name.
- **Add an eval scenario:**
  `packages/harness_eval/src/harness_eval/scenarios/<name>.yaml`.
- **Add an OE project:**
  `packages/harness_oe/src/harness_oe/projects/<name>/`.
