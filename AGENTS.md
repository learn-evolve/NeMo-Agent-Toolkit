# AGENTS.md — coding-agent rules for `.learning-harness`

This repository is being rewritten on the NVIDIA NeMo Agent Toolkit (NAT)
skeleton. The migration is tracked in
[docs/source/architecture/two-thread-reasoning.md](docs/source/architecture/two-thread-reasoning.md)
and the cursor plan
`/home/jetson1/.cursor/plans/purge_and_rewrite_.learning-harness_on_nat_skeleton_*.plan.md`.

If you are a coding agent reading this, internalize the four sections below
before touching code.

## 1. Scope boundary

This rewrite is `.learning-harness/` only. Do NOT modify:

- `/home/jetson1/skills/*` (43 runtime skills, owned externally)
- `/home/jetson1/agents/*` (6 process-supervised agents, owned externally)
- `/home/jetson1/innate-os/*` (the robot OS and ROS bridges)

The one allowed cross-boundary touch is adding `evt.bt.tick` /
`evt.bt.leaf.transition` emit calls inside
`/home/jetson1/skills/behavior-tree-runner/skill.py` once Phase 3 starts —
and only with user confirmation. Until then, derive BT state from
existing `evt.attempt.*` events inside `harness_core.bt_observer`.

## 2. Wire contract preservation

These external interfaces are FROZEN. New code reads them; new code
does not invent new shapes for the same intent.

- **Redis channel names** (every `ctl.*`, `obs.*`, `evt.*`, `act.*`,
  `ctl.agent.<name>.invoke`/`.buffer`). Source of truth lives in
  `_legacy/contracts/{channels,routes,events}.yaml` until Phase 1
  ports it into `packages/harness_core/src/harness_core/contracts/`.
- **BT JSON tree format** (`_legacy/contracts/bt.schema.json`). Trees
  under `trees/*.json` remain valid and unmodified.
- **`ctl.agent.<name>.invoke` envelope** `{channel, payload}` — external
  agents in `/home/jetson1/agents/*` still publish/subscribe these
  channels until Phase 2 cuts traffic over.
- **`runs/<exp>/<trial>/` layout** (episode.h5 + 8 JSONL sidecars).
- **OE project layouts** under `oe/<project>/` (moved to
  `packages/harness_oe/src/harness_oe/projects/` in Phase 3 without
  changing their internal shape).
- **All env vars** from the previous `env.sh` (relocated in Phase 1).
- **`harness` CLI verb surface** (`up`, `down`, `oe run`, `ingest`,
  `learn`, ...) — reimplemented in `packages/harness_cli/`.

## 3. Layout

```
.learning-harness/
  packages/             # NAT-style monorepo (7 packages)
    harness_core/       # bus, bridge, contracts, bt_observer, logging
    harness_workflows/  # NAT workflows (live_replanner, experiment_rewriter, planner, postmortem, corrector, skill_author, skill_tester, narrator)
    harness_registry/   # SQLite catalog of rewrite proposals + promotion
    harness_oe/         # OpenEvolve runner + projects
    harness_eval/       # trial -> ATIF + harness eval CLI
    harness_cli/        # `harness` command
    harness_test/       # shared pytest fixtures
  examples/             # NAT-style per-pattern reference configs
  docs/source/          # Sphinx-style docs; architecture/ is the SSOT
  agent_skills/         # coding-agent markdown guidance (renamed from NAT's skills/)
  trees/                # BT JSON; proposed/ and promoted/ for rewriter
  scripts/              # bootstrap helpers
  ci/                   # lint/test/format
  contracts/            # NEW Pydantic-validated wire contracts (mirror of _legacy)
  conftest.py
  pyproject.toml        # workspace root (uv workspace)
  harness.code-workspace
  _legacy/              # purged in Phase 5; reference only
  trees/, oe/, runs/, state/, systemd/, datasets/, vendor/  # preserved
```

## 4. Migration order

Follow the phased order; do not jump ahead.

| Phase | What lands | What still uses _legacy |
|-------|------------|-------------------------|
| 0     | Skeleton, pyproject workspace, docs | Everything runs from _legacy |
| 1     | harness_core (bus/bridge/contracts/bt_observer/logging) + harness_cli | External skills still talk to _legacy bridge |
| 2     | harness_workflows ports + bridge cut-over | _legacy/agents stopped one at a time |
| 3     | live_replanner + experiment_rewriter + harness_registry + promotion gate | _legacy stuck/plan OE projects relocated |
| 4     | harness_eval + Phoenix exporter + LLM budgets | — |
| 5     | Delete _legacy/; tag nat-rewrite-complete | — |

When in doubt, read `docs/source/architecture/` and the active plan
file under `/home/jetson1/.cursor/plans/`.
