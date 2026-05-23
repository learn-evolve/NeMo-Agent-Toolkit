# contracts/

NEW wire-level Pydantic-based contracts. Authored in Phase 1 inside
`packages/harness_core/src/harness_core/contracts/`; this directory
holds the YAML/JSON artifacts that those models read or generate
(channels list, routes table, event taxonomy, promotion deltas,
LLM budgets).

For the moment the source of truth is still under `_legacy/contracts/`.
Phase 1 ports and re-validates each file with round-trip tests.

| File                       | Replaces (legacy)                          | Lands |
|----------------------------|--------------------------------------------|-------|
| `channels.yaml`            | `_legacy/contracts/channels.yaml`          | Phase 1 |
| `routes.yaml`              | `_legacy/contracts/routes.yaml`            | Phase 1 |
| `events.yaml`              | `_legacy/contracts/events.yaml`            | Phase 1 |
| `policy.defaults.yaml`     | `_legacy/contracts/policy.defaults.yaml`   | Phase 1 |
| `interrupt_levels.yaml`    | `_legacy/contracts/interrupt_levels.yaml`  | Phase 1 |
| `timeouts.yaml`            | (new) replaces inline literals in BT trees | Phase 2 |
| `llm_budgets.yaml`         | (new) per-agent token/latency budgets      | Phase 3 |
| `promotion.yaml`           | (new) promotion-gate delta rule            | Phase 3 |
| `bt.schema.json`           | `_legacy/contracts/bt.schema.json`         | unchanged |
| `log_entry.schema.json`    | `_legacy/contracts/log_entry.schema.json`  | unchanged |
| `episode_message.schema.json` | same                                    | unchanged |
| `plan_request.schema.json` / `plan_response.schema.json` | same    | unchanged |
| `skill_version.schema.json` | same                                      | unchanged |
| `hf_eval_manifest.schema.json` | same                                   | unchanged |
| `eval-scenarios/`          | `_legacy/contracts/eval-scenarios/`        | Phase 4 |
