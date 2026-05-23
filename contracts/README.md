# contracts/

Wire-level contracts on the Redis bus and on disk. **This directory is
the single source of truth.** Pydantic models in
`packages/harness_core/src/harness_core/contracts/` parse these files
and add typing; round-trip tests in
`packages/harness_core/tests/test_*` prove the Pydantic shapes match
byte-for-byte.

| File                              | Purpose | Owner |
|-----------------------------------|---------|-------|
| `channels.yaml`                   | Every Redis channel name + payload shape | `harness_core.contracts.channels` |
| `routes.yaml`                     | Channel-glob -> target list dispatch table | `harness_core.bridge.router` (Phase 1b) |
| `events.yaml`                     | `evt.*` event taxonomy + per-event payload shapes | `harness_core.contracts.events` (Phase 1b) |
| `policy.defaults.yaml`            | Defaults for mid-corrector / bridge tunables | `harness_core.contracts.policy` (Phase 1b) |
| `interrupt_levels.yaml`           | Operator-interrupt severity taxonomy | `harness_core.contracts.interrupts` (Phase 1b) |
| `bt.schema.json`                  | JSON Schema for `trees/*.json` BT format | external BT runner |
| `log_entry.schema.json`           | JSON Schema for `evt.log` envelopes | `harness_core.contracts.log_entry` |
| `episode_message.schema.json`     | JSON Schema for state/messages/ LLM mirrors | `harness_core.contracts.episode_message` |
| `plan_request.schema.json`        | Planner input | Phase 2 planner workflow |
| `plan_response.schema.json`       | Planner output | Phase 2 planner workflow |
| `skill_version.schema.json`       | Skill version metadata | `harness_registry` (Phase 3) |
| `hf_eval_manifest.schema.json`    | HF dataset manifest for episode push | `harness_eval` (Phase 4) |
| `eval-scenarios/`                 | Eval scenario YAMLs | `harness_eval` (Phase 4) |
| `timeouts.yaml` (Phase 2)         | Single source for BT bus_wait + leaf timeouts | `harness_core.bridge` |
| `llm_budgets.yaml` (Phase 3)      | Per-agent token/latency budget enforced via NAT middleware | `harness_workflows` |
| `promotion.yaml` (Phase 3)        | Rewriter promotion-gate delta rule | `harness_registry` |

External producers (`/home/jetson1/skills/*`, `/home/jetson1/agents/*`,
the ROS `brain_harness_bridge`) read these files via their absolute
path under `HARNESS_ROOT/contracts/` and must remain wire-compatible.
