# learning-harness

Robot continual-learning harness, rebuilt on the
[NVIDIA NeMo Agent Toolkit (NAT)](https://github.com/NVIDIA/NeMo-Agent-Toolkit)
skeleton. Drives the BT runner + skills + agents owned by
`/home/jetson1/skills/` and `/home/jetson1/agents/`, observes the
behavior tree, and runs two parallel reasoning threads on every
trial:

1. **`live_replanner`** — fast 2-5 Hz loop, small in-flight tree
   amendments via `ctl.plan.amend`.
2. **`experiment_rewriter`** — slow trigger-driven loop, captures a
   window of bus traffic, runs OpenEvolve, evaluates, routes
   proposals through a promotion gate, and updates a durable
   `harness_registry`.

## Status: rewrite in progress

This branch (`nat-rewrite/2026-05-22`) holds the NAT-skeleton rebuild.
The previous code lives under `_legacy/` and the last stable production
state lives on the `production-grade-2026-05-23` branch.

| Phase | Status |
|-------|--------|
| 0. Skeleton + workspace + docs | landed |
| 1. harness_core (bus/bridge/contracts) + harness_cli | pending |
| 2. Port HIGH/MID workflows + bridge cut-over | pending |
| 3. live_replanner + experiment_rewriter + harness_registry | pending |
| 4. harness_eval + Phoenix exporter + LLM budgets | pending |
| 5. Delete _legacy/; tag nat-rewrite-complete | pending |

## Layout

See [AGENTS.md](AGENTS.md). The single source of truth for design is
under [docs/source/architecture/](docs/source/architecture/):

- [two-thread-reasoning.md](docs/source/architecture/two-thread-reasoning.md)
- [rewrite-registry.md](docs/source/architecture/rewrite-registry.md)
- [bus-contracts.md](docs/source/architecture/bus-contracts.md)

## Running

The `harness` CLI is being rebuilt in `packages/harness_cli/`. Until
Phase 1 lands, run the robot from the previous branch:

```sh
git checkout production-grade-2026-05-23
```

Or invoke the legacy shell entrypoint directly:

```sh
./_legacy/bin/harness up
```

## Workspace setup (developers)

```sh
uv sync --all-extras
uv run pytest
```

## License

Apache-2.0 (same as upstream NAT). See [LICENSE](LICENSE).
