# learning-harness

Robot continual-learning harness, rebuilt on the
[NVIDIA NeMo Agent Toolkit (NAT)](https://github.com/NVIDIA/NeMo-Agent-Toolkit)
skeleton. Drives the BT runner + skills + agents owned by
`/home/jetson1/skills/` and `/home/jetson1/agents/`, observes the
behavior tree, and runs two parallel reasoning threads on every trial:

1. **`live_replanner`** — fast 2-5 Hz loop, small in-flight tree
   amendments via `ctl.plan.amend`.
2. **`experiment_rewriter`** — slow trigger-driven loop, captures a
   window of bus traffic, runs OpenEvolve, evaluates, routes proposals
   through a promotion gate, and updates a durable `harness_registry`.

## Status: rewrite in progress

This branch (`nat-rewrite/2026-05-22`) holds the NAT-skeleton rebuild.
The last stable production state lives on
`production-grade-2026-05-23`; pre-rewrite code is recoverable from the
git history of that branch.

| Phase | Status |
|-------|--------|
| 0. Skeleton + workspace + docs + contracts/ relocated | landed |
| 1a. harness_core bus + Pydantic contracts + tests | landed |
| 1b. harness_core bridge + log-stream + bt_observer | in progress |
| 1c. harness_cli verbs as NAT CLI entry-points | pending |
| 2. Port HIGH/MID workflows + bridge cut-over | pending |
| 3. live_replanner + experiment_rewriter + harness_registry | pending |
| 4. harness_eval + Phoenix exporter + LLM budgets | pending |
| 5. Tag `nat-rewrite-complete` | pending |

## Layout

See [AGENTS.md](AGENTS.md). The single source of truth for design is
under [docs/source/architecture/](docs/source/architecture/):

- [two-thread-reasoning.md](docs/source/architecture/two-thread-reasoning.md)
- [rewrite-registry.md](docs/source/architecture/rewrite-registry.md)
- [bus-contracts.md](docs/source/architecture/bus-contracts.md)
- [nat-primitives.md](docs/source/architecture/nat-primitives.md) — map
  of every NAT module we adopt directly.

Wire contracts (Redis channels, JSON schemas, BT format, OE projects)
live under [contracts/](contracts/) and
[packages/harness_oe/src/harness_oe/projects/](packages/harness_oe/src/harness_oe/projects/).

## Running

The `harness` CLI is being rebuilt in `packages/harness_cli/` on top of
the upstream `nat` CLI. Until Phase 1c lands, run the robot from the
previous branch:

```sh
git checkout production-grade-2026-05-23
./bin/harness up
```

## Workspace setup (developers)

```sh
uv sync --extra dev
./scripts/test.sh         # wraps `uv run pytest` with PYTHONPATH unset
```

`./scripts/test.sh` strips the ROS-injected `PYTHONPATH` so the Python
3.12 NAT environment is not polluted by Python 3.10 ROS packages.

## License

Apache-2.0 (same as upstream NAT). See [LICENSE](LICENSE).
