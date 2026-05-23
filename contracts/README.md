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
| `routes.yaml`                     | Channel-glob -> target list dispatch table | `harness_core.bridge.router` |
| `events.yaml`                     | `evt.*` event taxonomy + per-event payload shapes | `harness_core.contracts.events` |
| `policy.defaults.yaml`            | Defaults for mid-corrector / bridge tunables | `harness_core.contracts.policy` |
| `interrupt_levels.yaml`           | Operator-interrupt severity taxonomy | `harness_core.contracts.interrupts` |
| `bt.schema.json`                  | JSON Schema for `trees/*.json` BT format | external BT runner |
| `log_entry.schema.json`           | JSON Schema for `evt.log` envelopes | `harness_core.contracts.log_entry` |
| `episode_message.schema.json`     | JSON Schema for state/messages/ LLM mirrors | `harness_core.contracts.episode_message` |
| `plan_request.schema.json`        | Planner input | `harness_workflows.planner` |
| `plan_response.schema.json`       | Planner output | `harness_workflows.planner` |
| `skill_version.schema.json`       | Skill version metadata | `harness_registry` |
| `hf_eval_manifest.schema.json`    | HF dataset manifest for episode push | `harness_eval` |
| `eval-scenarios/`                 | Eval scenario YAMLs | `harness_eval` |

External producers (`/home/jetson1/skills/*`, `/home/jetson1/agents/*`,
the ROS `brain_harness_bridge`) read these files via their absolute
path under `HARNESS_ROOT/contracts/` and must remain wire-compatible.
