# learning-harness

Robot continual-learning harness, rebuilt on the
[NVIDIA NeMo Agent Toolkit (NAT)](https://github.com/NVIDIA/NeMo-Agent-Toolkit)
skeleton. Runtime skills still live in `/home/jetson1/skills`; this repo
owns the contracts, NAT workflow wrappers, logging/health infrastructure,
evaluation adapters, and CLI surface around them.

## Current shape

The repo now validates offline against installed NAT packages, with no
runtime dependency on `vendor/`.

- `harness_core`: Pydantic contract mirrors, route dispatch helpers,
  structured logging, and async health checks.
- `harness_workflows`: NAT `@register_function` components plus YAML
  workflows using `sequential_executor`, `parallel_executor`, and
  `router_agent`.
- `harness_eval`, `harness_oe`, `harness_registry`: thin package
  boundaries for ATIF/eval conversion, OpenEvolve projects, and rewrite
  promotion metadata.
- `examples/minimal_trial`: end-to-end NAT/LangChain smoke config.

## Layout

See [AGENTS.md](AGENTS.md). Design notes live under
[docs/source/architecture/](docs/source/architecture/):

- [two-thread-reasoning.md](docs/source/architecture/two-thread-reasoning.md)
- [rewrite-registry.md](docs/source/architecture/rewrite-registry.md)
- [bus-contracts.md](docs/source/architecture/bus-contracts.md)
- [nat-primitives.md](docs/source/architecture/nat-primitives.md) — map
  of every NAT module we adopt directly.

Wire contracts (Redis channels, JSON schemas, BT format, OE projects)
live under [contracts/](contracts/) and
[packages/harness_oe/src/harness_oe/projects/](packages/harness_oe/src/harness_oe/projects/).

## Validate

```sh
uv sync --extra dev
./scripts/test.sh
```

Run the NAT smoke workflow directly:

```sh
uv run nat run \
  --config_file=examples/minimal_trial/configs/nat_langchain_smoke.yml \
  --input "validate harness contracts"
```

`./scripts/test.sh` strips ROS-injected `PYTHONPATH` so the Python 3.12
NAT environment is not polluted by Python 3.10 ROS packages.

## Workflow agents

The active modular agent map is declared in
`packages/harness_workflows/src/harness_workflows/shared/configs/agent_roles.yml`:

- high planner / BT designer: Codex CLI, slow path, `planner`
- mid correct / retry: Codex CLI, medium path, `corrector`
- narrator: Claude Haiku, fast path, `narrator`
- perception scene VLM: Codex CLI VLM, `perception_scene_vlm`
- evaluator: Codex CLI, log/VLM parser, `skill_tester`

## License

Apache-2.0 (same as upstream NAT). See [LICENSE](LICENSE).
